from rest_framework import serializers

from .models import PDFMaterial, PDFReadProgress


class PDFMaterialSerializer(serializers.ModelSerializer):
    course_id = serializers.SerializerMethodField()

    class Meta:
        model = PDFMaterial
        fields = [
            "id",
            "lesson",
            "course_id",
            "title",
            "description",
            "pdf_file",
            "is_downloadable",
            "uploaded_by",
            "created_at",
        ]
        read_only_fields = ["uploaded_by", "created_at"]

    def get_course_id(self, obj):
        if obj.lesson_id and obj.lesson.section_id:
            return obj.lesson.section.course_id
        return None

    def validate_pdf_file(self, value):
        name = value.name.lower()
        if not name.endswith('.pdf'):
            raise serializers.ValidationError('Only PDF files are allowed.')
        if value.size > 50 * 1024 * 1024:
            raise serializers.ValidationError('PDF must be under 50MB.')
        content_type = getattr(value, 'content_type', '')
        if content_type and content_type != 'application/pdf':
            raise serializers.ValidationError('Invalid PDF MIME type.')
        return value


class PDFReadProgressSerializer(serializers.ModelSerializer):
    class Meta:
        model = PDFReadProgress
        fields = [
            "id",
            "student",
            "pdf",
            "pages_read",
            "total_pages",
            "time_spent_minutes",
            "last_read",
            "is_completed",
        ]
        read_only_fields = ["student", "pdf", "last_read"]

