from apps.courses.models import CourseEnrollment, CourseSection, Lesson, LessonProgress
from apps.videos.models import Video, VideoWatchProgress
from apps.pdfs.models import PDFMaterial, PDFReadProgress


def get_course_id_for_lesson(lesson):
    if lesson and lesson.section_id:
        return lesson.section.course_id
    return None


def get_course_id_for_video(video):
    if video and video.lesson_id and video.lesson.section_id:
        return video.lesson.section.course_id
    return None


def get_course_id_for_pdf(pdf):
    if pdf and pdf.lesson_id and pdf.lesson.section_id:
        return pdf.lesson.section.course_id
    return None


def is_enrolled(user, course_id):
    if not user or not user.is_authenticated:
        return False
    if getattr(user, 'role', None) in ('ADMIN', 'INSTRUCTOR'):
        return True
    return CourseEnrollment.objects.filter(student=user, course_id=course_id).exists()


def recalc_enrollment_progress(enrollment):
    """Recalculate progress_percentage / is_completed from lesson progress."""
    course = enrollment.course
    total = Lesson.objects.filter(section__course=course).count()
    if total == 0:
        # Fallback: videos + pdfs attached to course lessons.
        total_videos = Video.objects.filter(lesson__section__course=course).count()
        total_pdfs = PDFMaterial.objects.filter(lesson__section__course=course).count()
        done_videos = VideoWatchProgress.objects.filter(
            student=enrollment.student, video__lesson__section__course=course, is_completed=True
        ).count()
        done_pdfs = PDFReadProgress.objects.filter(
            student=enrollment.student, pdf__lesson__section__course=course, is_completed=True
        ).count()
        total = total_videos + total_pdfs
        done = done_videos + done_pdfs
    else:
        done = LessonProgress.objects.filter(enrollment=enrollment, is_completed=True).count()
    pct = round((done / total * 100) if total else 0, 2)
    enrollment.progress_percentage = pct
    enrollment.is_completed = pct >= 100
    enrollment.save(update_fields=['progress_percentage', 'is_completed'])
    return enrollment


def mark_lesson_complete_for_user(user, lesson):
    from apps.courses.models import CourseEnrollment
    course_id = get_course_id_for_lesson(lesson)
    if not course_id:
        return
    try:
        enrollment = CourseEnrollment.objects.get(student=user, course_id=course_id)
    except CourseEnrollment.DoesNotExist:
        return
    lp, _ = LessonProgress.objects.get_or_create(enrollment=enrollment, lesson=lesson)
    if not lp.is_completed:
        lp.is_completed = True
        lp.save(update_fields=['is_completed'])
    recalc_enrollment_progress(enrollment)
