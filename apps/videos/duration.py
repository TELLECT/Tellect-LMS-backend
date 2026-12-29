import logging

logger = logging.getLogger(__name__)


def read_duration(video_file):
    """Length of an open video file in whole seconds, or 0 if it can't be read."""
    from pymediainfo import MediaInfo
    try:
        video_file.seek(0)
        tracks = MediaInfo.parse(video_file).tracks
        milliseconds = next((t.duration for t in tracks if t.track_type == 'General' and t.duration), 0)
        return round(float(milliseconds) / 1000)
    except Exception:
        # An unreadable file must not block the upload.
        logger.exception('Could not read the length of %s', video_file.name)
        return 0
    finally:
        video_file.seek(0)
