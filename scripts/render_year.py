#!/usr/bin/env python3
"""Render the dated assignments in one year of planning/talk-buckets.txt."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit


STATIC_CLIPS = ('Intro.mp4', 'Bows x6.mp4', 'Bowl.mp4')
REQUIRED_COLUMNS = {'Meeting date', 'State', 'File prefix', 'Observance', 'Source date', 'Talk', 'MP3 URL', 'Notes'}
SPECIAL_DAYS = ('magha puja', 'visakha puja', 'asalha puja', 'anapanasati day')


@dataclass(frozen=True)
class Assignment:
    day: date
    prefix: str
    title: str
    source_date: str
    url: str
    observance: str
    carry_over: bool

    @property
    def stem(self):
        title = re.sub(r'[/\\:\x00-\x1f]', ' - ', unicodedata.normalize('NFC', self.title))
        return f'{self.prefix}_{title}_{self.source_date}'


@dataclass(frozen=True)
class Job:
    assignment: Assignment
    destination: Path
    existing: bool
    source: Path | None = None
    photo: Path | None = None
    chant: Path | None = None


def read_year(bucket, year):
    sections = re.findall(rf'^\[{year}\]\s*\n(.*?)(?=^\[|\Z)', bucket.read_text(encoding='utf-8'), re.M | re.S)
    if len(sections) != 1:
        raise ValueError(f'{bucket} must contain exactly one [{year}] section.')

    lines = (line for line in sections[0].splitlines() if line.strip() and not line.startswith('#'))
    table = csv.DictReader(lines, delimiter='\t', quoting=csv.QUOTE_NONE)
    if not REQUIRED_COLUMNS.issubset(table.fieldnames or []):
        raise ValueError(f'The [{year}] section is missing one or more required columns.')

    assignments = []
    for row in table:
        if None in row or None in row.values():
            raise ValueError(f'Invalid field count in the [{year}] section at {row.get("Meeting date", "unknown date")}.')
        day = date.fromisoformat(row['Meeting date'])
        prefix = row['File prefix']
        title = row['Talk'].strip()
        source_date = row['Source date']
        url = row['MP3 URL']
        state = row['State']
        carry = state == 'CARRY_OVER' or (state == 'PLAYED' and row['Notes'].startswith('Existing MP4'))
        if day.year != year or state not in ('SCHEDULED', 'CARRY_OVER', 'PLAYED'):
            raise ValueError(f'{day}: every row must be assigned to a video for {year}.')
        if not re.fullmatch(r'[0-9]+', prefix) or not title or not re.fullmatch(r'\d{4}(?:-\d{2}(?:-\d{2})?)?', source_date):
            raise ValueError(f'{day}: a numeric prefix, talk title and source date are required.')
        if not carry:
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or not parsed.hostname or parsed.username or not parsed.path.lower().endswith('.mp3'):
                raise ValueError(f'{day}: expected a direct HTTPS MP3 URL.')
        assignments.append(Assignment(day, prefix, title, source_date, url, row['Observance'], carry))

    dates = {r.day for r in assignments}
    prefixes = {int(r.prefix) for r in assignments}
    urls = [r.url for r in assignments if r.url]
    if not assignments or len(dates) != len(assignments) or len(prefixes) != len(assignments) or len(urls) != len(set(urls)):
        raise ValueError(f'[{year}] must contain unique meeting dates, file prefixes and recording URLs.')
    return sorted(assignments, key=lambda row: row.day)


def plain(value):
    return ''.join(ch for ch in unicodedata.normalize('NFKD', value.casefold()) if not unicodedata.combining(ch))


def check_calendar(calendar, assignments):
    if not calendar.is_file():
        return
    by_day = {row.day: row for row in assignments}
    calendar_days = set()
    for raw, annotation in re.findall(r'^([A-Z][a-z]{2} \d+, \d{4})[ \t]+(.*)$', calendar.read_text(encoding='utf-8'), re.M):
        day = datetime.strptime(raw, '%b %d, %Y').date()
        if day in calendar_days:
            raise ValueError(f'Duplicate date in {calendar}: {day}.')
        calendar_days.add(day)
        for name in SPECIAL_DAYS:
            if name in plain(annotation) and (day not in by_day or plain(by_day[day].observance) != name):
                raise ValueError(f'{day}: the calendar requires a {name} assignment in the bucket.')
    if calendar_days != by_day.keys():
        missing = sorted(calendar_days - by_day.keys())
        extra = sorted(by_day.keys() - calendar_days)
        raise ValueError(f'The bucket and {calendar} differ. Missing {missing}. Extra {extra}.')


def probe(path):
    info = subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], text=True)
    return json.loads(info)


def duration(info):
    seconds = float(info['format']['duration'])
    if not 0 < seconds < float('inf'):
        raise ValueError('Media duration must be positive and finite.')
    return seconds


def check_video(path, expected=None):
    info = probe(path)
    videos = [s for s in info['streams'] if s['codec_type'] == 'video']
    audios = [s for s in info['streams'] if s['codec_type'] == 'audio']
    if len(videos) != 1 or len(audios) != 1:
        raise ValueError(f'{path}: expected one video track and one audio track.')
    video, audio = videos[0], audios[0]
    if (video['codec_name'], video['width'], video['height']) != ('h264', 1280, 720):
        raise ValueError(f'{path}: expected 1280×720 H.264 video.')
    if (audio['codec_name'], audio['channels'], audio['sample_rate']) != ('aac', 2, '44100'):
        raise ValueError(f'{path}: expected stereo AAC at 44.1 kHz.')
    if expected is not None and abs(duration(info) - expected) > 2.25:
        raise ValueError(f'{path}: duration {duration(info):.2f}s differs from the expected {expected:.2f}s.')
    return duration(info)


def files_in(directory, suffixes):
    return sorted(path for path in directory.rglob('*') if path.is_file() and path.suffix.lower() in suffixes)


def prepare(project, year, assignments):
    photo_files = files_in(project/'photos', {'.jpg', '.jpeg', '.png', '.webp'})
    photos = list({hashlib.sha256(path.read_bytes()).digest(): path for path in photo_files}.values())
    chants = files_in(project/'chants', {'.mp4'})
    random.Random(year).shuffle(photos)
    tracks = {}
    for path in files_in(project/'talks', {'.mp3'}):
        tracks.setdefault(unicodedata.normalize('NFC', path.name), []).append(path)
    if any(not row.carry_over for row in assignments) and not (photos and chants):
        raise ValueError('At least one photo and one chant are required.')

    jobs = []
    index = 0
    for row in assignments:
        day_dir = project/'_organized'/row.day.isoformat()
        videos = sorted(path for path in day_dir.glob('*.mp4') if path.is_file())
        if row.carry_over:
            copies = sorted(path for path in project.glob(f'{row.prefix}_*.mp4') if path.is_file())
            if len(copies) > 1:
                raise ValueError(f'{row.day}: more than one carry-over MP4 starts with {row.prefix}_.')
            source = copies[0] if copies else None
            destination = day_dir / (source.name if source else f'{row.stem}.mp4')
            if not source and destination not in videos:
                raise ValueError(f'{row.day}: put the carry-over MP4 at the project root with prefix {row.prefix}_.')
            job = Job(row, destination, destination in videos, source=source)
        else:
            photo = photos[index % len(photos)]
            chant = chants[(index // 4) % len(chants)]
            index += 1
            destination = day_dir / f'{row.stem}.mp4'
            candidates = tracks.get(f'{row.stem}.mp3', [])
            if len(candidates) > 1 and destination not in videos:
                raise ValueError(f'{row.day}: more than one local MP3 matches {row.stem}.')
            source = candidates[0] if candidates else None
            job = Job(row, destination, destination in videos, source, photo, chant)
        if videos and videos != [job.destination]:
            raise ValueError(f'{row.day}: {day_dir} already holds a different MP4 assignment.')
        if job.existing:
            check_video(job.destination)
        jobs.append(job)

    if any(not j.existing and not j.assignment.carry_over for j in jobs):
        for name in STATIC_CLIPS:
            if not (project/'static'/name).is_file():
                raise ValueError(f'Missing static clip: {project / "static" / name}')
        if not (project/'scripts/uposatha_generator.sh').is_file():
            raise ValueError('Missing scripts/uposatha_generator.sh.')
    return jobs, len(photos), len(chants)


def check_mp3(path):
    info = probe(path)
    if not any(s['codec_type'] == 'audio' and s['codec_name'] == 'mp3' for s in info['streams']):
        raise ValueError(f'{path}: expected an MP3 audio stream.')
    return duration(info)


def talk_audio(job, workspace, cache):
    target = workspace/'talks'/f'{job.assignment.stem}.mp3'
    if job.source:
        shutil.copyfile(job.source, target)
        return target, check_mp3(target)

    url = job.assignment.url
    cached = cache / (hashlib.sha256(url.encode()).hexdigest() + '.mp3')
    if cached.is_file():
        shutil.copyfile(cached, target)
        return target, check_mp3(target)
    subprocess.run(['curl', '--fail', '--location', '--proto', '=https', '--proto-redir', '=https',
                    '--silent', '--show-error', '--retry', '2', '--connect-timeout', '15', '--max-time', '180',
                    '--output', str(target), '--', url], check=True)
    seconds = check_mp3(target)
    try:
        os.link(target, cached)
    except FileExistsError:
        pass
    return target, seconds


def true_peak(path):
    result = subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', '-xerror', '-v', 'info', '-i', str(path),
                             '-map', '0:v:0', '-map', '0:a:0', '-af', 'ebur128=peak=true:framelog=verbose',
                             '-f', 'null', '-'], capture_output=True, text=True)
    match = re.search(r'Peak:\s+([-+0-9.]+|-inf) dBFS', result.stderr)
    if result.returncode or not match:
        raise ValueError(f'{path.name}: full decode or true-peak check failed.\n{result.stderr[-800:]}')
    return float(match[1])


def render(project, job, workspace, cache, log):
    for name in ('scripts', 'talks', 'photos', 'chants', 'static'):
        (workspace/name).mkdir()
    script = workspace/'scripts/uposatha_generator.sh'
    shutil.copyfile(project/'scripts'/script.name, script)
    audio, audio_seconds = talk_audio(job, workspace, cache)
    expected = audio_seconds
    for filename in STATIC_CLIPS:
        source = project/'static'/filename
        shutil.copyfile(source, workspace/'static'/filename)
        expected += duration(probe(source))
    for source, directory in ((job.photo, 'photos'), (job.chant, 'chants')):
        shutil.copyfile(source, workspace/directory/source.name)
    expected += duration(probe(job.chant))
    with log.open('w', encoding='utf-8') as trace:
        subprocess.run(['zsh', str(script)], cwd=workspace, stdout=trace, stderr=subprocess.STDOUT, check=True)
    video = workspace/'_output'/audio.with_suffix('.mp4').name
    if not video.is_file():
        raise ValueError(f'Generator produced no video. See {log}.')
    check_video(video, expected)
    return video, expected


def finish_job(project, job, run_dir, cache):
    with tempfile.TemporaryDirectory(prefix=f'{job.assignment.day}-', dir=run_dir) as temporary:
        workspace = Path(temporary)
        log = run_dir/f'{job.assignment.day}.log'
        if job.assignment.carry_over:
            video = workspace/job.destination.name
            shutil.copyfile(job.source, video)
            expected = check_video(video)
        else:
            video, expected = render(project, job, workspace, cache, log)

        peak = true_peak(video)
        if peak >= 0:
            adjusted = workspace/'audio-adjusted.mp4'
            subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', '-v', 'error', '-xerror', '-i', str(video),
                            '-map', '0:v:0', '-map', '0:a:0', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                            '-af', f'volume={-1.5 - peak:.2f}dB', '-movflags', '+faststart', str(adjusted)], check=True)
            video = adjusted
            check_video(video, expected)
            peak = true_peak(video)
            if peak >= 0:
                raise ValueError('The corrected audio still peaks above full scale.')

        job.destination.parent.mkdir(parents=True, exist_ok=True)
        # The staged MP4 is complete. An exclusive link publishes it without overwriting a result.
        os.link(video, job.destination)
    return peak


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('year', type=int)
    parser.add_argument('--workers', type=int, default=3, help='concurrent renders (default: 3)')
    parser.add_argument('--check', action='store_true', help='validate assignments and existing files without rendering')
    args = parser.parse_args()
    if args.workers < 1:
        parser.error('--workers must be at least one')
    for command in ('ffmpeg', 'ffprobe', 'zsh', 'curl'):
        if not shutil.which(command):
            parser.error(f'{command} is required')

    project = Path(__file__).resolve().parents[1]
    year = args.year
    assignments = read_year(project/'planning/talk-buckets.txt', year)
    check_calendar(project/'planning'/str(year)/'dates.txt', assignments)
    jobs, photos, chants = prepare(project, year, assignments)
    pending = [j for j in jobs if not j.existing]
    count = len(jobs)
    special = sum(bool(j.assignment.observance) for j in jobs)
    download = sum(j.source is None and not j.assignment.carry_over for j in pending)
    print(f'{year}: {count} assignments, {special} special dates, {count - len(pending)} existing, '
          f'{len(pending)} to render or copy, {download} archive MP3s to resolve. {photos} photos and {chants} chants.', flush=True)
    if args.check or not pending:
        return

    run_dir = project/'_output'/f'render-{year}'
    cache = run_dir/'audio-cache'
    cache.mkdir(parents=True, exist_ok=True)
    success, failed = count - len(pending), []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = {pool.submit(finish_job, project, job, run_dir, cache): job for job in pending}
        for task in as_completed(tasks):
            job = tasks[task]
            try:
                peak = task.result()
                success += 1
                print(f'{success}/{count} {job.assignment.day} {job.destination.name} ({peak:.1f} dBTP)', flush=True)
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                failed.append(job.assignment.day)
                print(f'{job.assignment.day} failed: {error}', file=sys.stderr, flush=True)
    if failed:
        raise ValueError(f'{len(failed)} assignments failed. Logs are in {run_dir}. Rerunning resumes empty dates.')
    print(f'{success} dated videos in {project / "_organized"}', flush=True)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
