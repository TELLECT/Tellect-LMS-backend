"""Record the length of videos uploaded before the server did it itself."""
from django.core.management.base import BaseCommand

from apps.videos.duration import read_duration
from apps.videos.models import Video


class Command(BaseCommand):
    help = 'Fill in duration_seconds for videos that have none'

    def handle(self, *args, **options):
        for video in Video.objects.filter(duration_seconds=0).exclude(video_file=''):
            try:
                with video.video_file.open('rb') as f:
                    seconds = read_duration(f)
            except OSError as exc:
                self.stderr.write(f'{video.pk} {video.title}: {exc}')
                continue
            Video.objects.filter(pk=video.pk).update(duration_seconds=seconds)
            self.stdout.write(f'{video.pk} {video.title}: {seconds}s')
