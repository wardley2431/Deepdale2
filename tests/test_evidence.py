import io

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image

from services.evidence import validate_image
from services.workflows import review_evidence

from .base import DomainTestCase, png_bytes


class UploadValidationTests(SimpleTestCase):
    def test_valid_png_is_sanitised_and_randomly_named(self):
        uploaded = SimpleUploadedFile('../../unsafe.php', png_bytes(), content_type='application/octet-stream')
        cleaned = validate_image(uploaded)
        self.assertNotIn('unsafe', cleaned.name)
        self.assertNotIn('..', cleaned.name)
        self.assertNotIn('/', cleaned.name)
        Image.open(cleaned).verify()

    def test_valid_jpeg(self):
        stream = io.BytesIO()
        Image.new('RGB', (4, 4)).save(stream, format='JPEG')
        Image.open(validate_image(SimpleUploadedFile('proof.jpg', stream.getvalue()))).verify()

    def test_spoofed_extension_and_mime_are_rejected(self):
        with self.assertRaises(ValidationError):
            validate_image(SimpleUploadedFile('proof.png', b'<script>bad</script>', content_type='image/png'))

    def test_unsupported_real_image_format_is_rejected(self):
        stream = io.BytesIO()
        Image.new('RGB', (4, 4)).save(stream, format='GIF')
        with self.assertRaises(ValidationError):
            validate_image(SimpleUploadedFile('proof.gif', stream.getvalue()))

    @override_settings(MAX_UPLOAD_BYTES=10)
    def test_configurable_upload_size_limit(self):
        with self.assertRaises(ValidationError):
            validate_image(SimpleUploadedFile('proof.png', png_bytes()))

    @override_settings(MAX_IMAGE_PIXELS=100)
    def test_decoded_image_pixel_limit(self):
        with self.assertRaises(ValidationError):
            validate_image(SimpleUploadedFile('proof.png', png_bytes()))


class EvidenceMarkingTests(DomainTestCase):
    def test_screenshot_only_task_can_be_submitted_and_marked(self):
        self.task.selected_fields.all().delete()
        self.require_evidence()
        log = self.make_log()
        self.upload(log)
        self.submit(log)
        self.assertTrue(log.pending_review)
        self.assertEqual(log.total_available, 2)
        self.assertEqual(log.results.count(), 0)
        review_evidence(log.evidence.get(), self.instructor, True)
        log.refresh_from_db()
        self.assertEqual(log.percentage, 100)

    def test_completely_empty_task_cannot_be_submitted(self):
        self.task.selected_fields.all().delete()
        with self.assertRaises(ValidationError):
            self.submit(self.make_log())

    def test_no_evidence_required_has_no_pending_review(self):
        log = self.submit(self.make_log())
        self.assertFalse(log.pending_review)
        self.assertEqual(log.total_available, 10)

    def test_one_required_screenshot_pending_then_approved(self):
        self.require_evidence()
        log = self.make_log()
        self.upload(log)
        self.submit(log)
        self.assertTrue(log.pending_review)
        self.assertEqual(log.total_available, 12)
        review_evidence(log.evidence.get(), self.cover, True, 'Measurement clearly visible')
        log.refresh_from_db()
        self.assertFalse(log.pending_review)
        self.assertEqual(log.total_awarded, 12)
        self.assertEqual(log.percentage, 100)
        self.assertEqual(log.evidence.get().comment, 'Measurement clearly visible')

    def test_two_required_screenshots_have_independent_review_and_marks(self):
        self.require_evidence(count=2)
        log = self.make_log()
        self.upload(log, 1)
        self.upload(log, 2)
        self.submit(log)
        self.assertEqual(log.total_available, 14)
        first, second = list(log.evidence.order_by('position'))
        review_evidence(first, self.instructor, True, 'Correct')
        self.assertTrue(log.pending_review)
        review_evidence(second, self.instructor, False, 'Incorrect scale')
        log.refresh_from_db()
        self.assertFalse(log.pending_review)
        self.assertEqual(log.total_awarded, 12)
        self.assertEqual(log.evidence.get(position=2).status, 'rejected')

    def test_missing_required_image_remains_pending_and_cannot_be_approved(self):
        self.require_evidence()
        log = self.submit(self.make_log())
        evidence = log.evidence.get()
        self.assertTrue(log.pending_review)
        with self.assertRaises(ValidationError):
            review_evidence(evidence, self.instructor, True)
        review_evidence(evidence, self.instructor, False, 'Required screenshot missing')
        log.refresh_from_db()
        self.assertFalse(log.pending_review)
        self.assertEqual(log.total_awarded, 10)

    def test_screenshot_marks_are_submission_snapshot(self):
        self.require_evidence()
        log = self.make_log()
        self.upload(log)
        self.submit(log)
        self.settings.screenshot_marks = 40
        self.settings.save()
        review_evidence(log.evidence.get(), self.instructor, True)
        log.refresh_from_db()
        self.assertEqual(log.total_available, 12)
        self.assertEqual(log.total_awarded, 12)
