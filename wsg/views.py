from dataclasses import asdict
from functools import wraps
import json

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, RequestDataTooBig, ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from audit.services import record
from catalogue.models import ModulationField
from training.models import SignalValue
from training.views import allowed_task
from . import engine
from .forms import BindingFormSet, CaptureReferenceForm, MappingForm
from .models import GeneratedCapture, GeneratorMapping


def staff_only(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_instructor:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def locked_actor(request, administrator=False):
    user = get_user_model().objects.select_for_update(of=('self',)).filter(pk=request.user.pk, is_active=True).first()
    if user is None or not (user.is_administrator if administrator else user.is_instructor):
        raise PermissionDenied
    return user


def private(response):
    response['Cache-Control'] = 'no-store, private'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@staff_only
@require_GET
def home(request):
    captures = GeneratedCapture.objects.only('id', 'created_at', 'signal_file_id').order_by('-created_at')[:12]
    return private(render(request, 'wsg/home.html', {'captures': captures}))


@staff_only
@require_POST
def generate(request):
    try:
        if len(request.body) > 250_000:
            return private(JsonResponse({'error': 'Generator payload is too large.'}, status=413))
        payload = json.loads(request.body.decode('utf-8'), parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Only finite numbers are accepted.')))
        if not isinstance(payload, dict):
            raise ValueError('Generator settings must be a JSON object.')
        config = engine.parse_config(payload)
        # JSONB cannot store these Unicode characters; reject before synthesis.
        for text in (config.ascii_text, config.bitstring, config.tone_symbols):
            if '\x00' in text:
                raise ValueError('Payload text cannot contain a NUL character.')
            text.encode('utf-8')
        signal = engine.build_signal(config)
        metadata = {
            'mode': config.mode, 'fs': config.fs, 'baud': config.baud,
            'samples': len(signal), 'duration': round(len(signal) / config.fs, 4),
            'durationMs': round(len(signal) * 1000 / config.fs, 4),
            'peak': round(max((abs(x) for x in signal), default=0), 6),
            'rms': round(engine.rms(signal), 6),
            'impair': bool(config.impairments and config.impairments.enable), 'seed': config.seed,
        }
        plots = {'timeSeries': engine.decimate_time_series(signal, config.fs), 'spectrum': engine.compute_spectrum(signal, config.fs)}
        pcm = engine.float_to_int16(signal)
        csv = engine.csv_preview_bytes(signal, config.fs)
        with transaction.atomic():
            actor = locked_actor(request)
            capture = GeneratedCapture.objects.create(creator=actor, config=asdict(config), metadata=metadata, plots=plots, pcm=pcm, csv_preview=csv)
            record(actor, 'wsg.capture_generated', capture, after={'mode': config.mode, 'samples': len(signal)})
    except RequestDataTooBig:
        return private(JsonResponse({'error': 'Generator payload is too large.'}, status=413))
    except (ValueError, TypeError, OverflowError, UnicodeError) as exc:
        return private(JsonResponse({'error': str(exc)}, status=400))
    return private(JsonResponse({
        'artifactId': str(capture.pk), 'metadata': metadata, **plots,
        'downloads': {kind: reverse('wsg:artifact_download', args=[capture.pk, kind]) for kind in ('wav', 'raw16', 'csv')},
        'createTaskUrl': reverse('wsg:review_capture', args=[capture.pk]),
    }))


def capture_response(capture, kind):
    if kind == 'wav':
        content = engine.pcm_wav_bytes(bytes(capture.pcm), capture.config['fs'])
        content_type, extension = 'audio/wav', 'wav'
    elif kind == 'raw16':
        content, content_type, extension = bytes(capture.pcm), 'application/octet-stream', '16t'
    elif kind == 'csv':
        content, content_type, extension = bytes(capture.csv_preview), 'text/csv; charset=utf-8', 'csv'
    else:
        raise Http404
    response = HttpResponse(content, content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="capture_{str(capture.pk)[:8]}.{extension}"'
    return private(response)


@staff_only
@require_GET
def artifact_download(request, pk, kind):
    return capture_response(get_object_or_404(GeneratedCapture, pk=pk), kind)


@login_required
@require_GET
def task_download(request, task_id, kind):
    if kind not in ('wav', 'raw16'):
        raise Http404
    task = allowed_task(request, task_id)
    capture = get_object_or_404(GeneratedCapture, signal_file_id=task.signal_file_id)
    return capture_response(capture, kind)


@staff_only
def review_capture(request, pk):
    capture = get_object_or_404(GeneratedCapture, pk=pk)
    if capture.signal_file_id:
        return redirect(reverse('task_create') + f'?signal={capture.signal_file_id}')
    mapping = GeneratorMapping.objects.filter(mode=capture.config['mode']).select_related('modulation').first()
    if mapping is None:
        messages.error(request, 'An Administrator must configure WSG reference mappings before creating a Task.')
        return redirect('wsg:home')
    form = CaptureReferenceForm(request.POST or None, capture=capture, mapping=mapping)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            actor = locked_actor(request)
            current = GeneratedCapture.objects.select_for_update(of=('self',)).get(pk=capture.pk)
            if current.signal_file_id:
                return redirect(reverse('task_create') + f'?signal={current.signal_file_id}')
            signal = form.save(commit=False)
            signal.creator = actor
            signal.save()
            values = {}
            for field in form.measurement_definitions:
                value = SignalValue(signal_file=signal, field=field)
                value.set_value(form.cleaned_data[f'value_{field.pk}'])
                value.full_clean()
                value.save()
                values[field.key] = str(value.value) if value.value is not None else None
            current.signal_file = signal
            current.save(update_fields=['signal_file'])
            record(actor, 'signal.created', signal, after={'name': signal.name, 'modulation': str(signal.modulation), 'reference_values': values}, context={'generated_capture': str(current.pk)})
        return redirect(reverse('task_create') + f'?signal={signal.pk}')
    return private(render(request, 'wsg/review.html', {'form': form, 'capture': capture, 'mapping': mapping}))


@staff_only
def mappings(request, mode=None):
    if not request.user.is_administrator:
        raise PermissionDenied
    if mode is None:
        return private(render(request, 'wsg/mappings.html', {'mappings': GeneratorMapping.objects.select_related('modulation')}))
    mapping = get_object_or_404(GeneratorMapping, mode=mode)
    form = MappingForm(request.POST or None, instance=mapping)
    formset = BindingFormSet(request.POST or None, instance=mapping, prefix='bindings', form_kwargs={'mode': mapping.mode})
    if request.method == 'POST' and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            actor = locked_actor(request, administrator=True)
            previous = GeneratorMapping.objects.select_for_update().get(pk=mapping.pk)
            before = {'modulation': previous.modulation_id, 'bindings': list(previous.bindings.values('field_id', 'source', 'multiplier'))}
            mapping = form.save()
            formset.save()
            # A multiplier change must not make e.g. FSK-only measurements
            # applicable to a mixed Multitone task, or restore an edited catalogue.
            fields_to_link = list(formset.new_objects)
            fields_to_link.extend(row for row, changed in formset.changed_objects if 'field' in changed)
            if previous.modulation_id != mapping.modulation_id:
                fields_to_link = mapping.bindings.select_related('field')
            for binding in fields_to_link:
                if not binding.field.common:
                    ModulationField.objects.get_or_create(modulation=mapping.modulation, field=binding.field)
            record(actor, 'settings.wsg_mapping.updated', mapping, before=before, after={'modulation': mapping.modulation_id, 'bindings': list(mapping.bindings.values('field_id', 'source', 'multiplier'))}, settings_change=True)
        messages.success(request, 'Generator reference mapping saved. Existing Signal Files are unchanged.')
        return redirect('wsg:mappings')
    return private(render(request, 'wsg/mapping_form.html', {'form': form, 'formset': formset, 'mapping': mapping}))
