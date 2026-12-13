from __future__ import annotations

import csv
import io
import json
import math
import random
import wave
from dataclasses import dataclass
from typing import Any


MAX_SAMPLES = 1_200_000
UPSTREAM_BLOB_SHA = 'a893ac8b21c5dafd6d4fc92b6d956b5aef488454'


@dataclass
class Impairments:
    enable: bool = False
    snr_db: float = 60.0
    fade_depth: float = 0.0
    fade_rate_hz: float = 0.0
    fade_floor: float = 1.0
    interferers: int = 0
    interference_percent: float = 35.0
    int_max_off_hz: float = 800.0
    int_level_dbc: float = -30.0
    impulse_prob: float = 0.0
    impulse_len_ms: float = 3.0
    impulse_level_rms: float = 3.0
    noise_seed_off: int = 1000


@dataclass
class SignalConfig:
    mode: str = "fsk"
    fs: int = 48_000
    baud: float = 200.0
    amp: float = 0.9
    seed: int = 42
    fade_ms: float = 5.0
    pre: float = 0.15
    post: float = 0.15
    bits: int = 2_000
    payload_mode: str = "random"
    ascii_text: str = ""
    bitstring: str = ""
    tone_symbols: str = ""
    fc: float = 1_700.0
    exc: float = 1_000.0
    m_value: int = 4
    spacing: float = 300.0
    gray: bool = True
    symbols: int = 2_000
    mt_ncar: int = 8
    mt_start: float = 600.0
    mt_spacing: float = 250.0
    mt_exc: float = 120.0
    mt_mod: str = "mixed"
    mt_psk_m: int = 4
    mt_psk_share: float = 0.5
    impairments: Impairments | None = None


def clamp_float(value: Any, minimum: float, maximum: float, default: float) -> float:
    try:
        numeric = float(value)
        if not math.isfinite(numeric):
            return default
    except (TypeError, ValueError, OverflowError):
        numeric = default
    return max(minimum, min(maximum, numeric))


def clamp_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    try:
        numeric = int(float(value))
    except (TypeError, ValueError, OverflowError):
        numeric = default
    return max(minimum, min(maximum, numeric))


def is_pow2(value: int) -> bool:
    return value >= 2 and (value & (value - 1)) == 0


def random_bits(count: int, seed: int) -> list[int]:
    generator = random.Random(seed & 0xFFFFFFFF)
    return [1 if generator.random() > 0.5 else 0 for _ in range(count)]


def parse_bitstring(value: str) -> list[int]:
    cleaned = "".join(ch for ch in str(value or "") if ch not in " \t\r\n")
    if not cleaned:
        raise ValueError("bitstring is empty")
    if any(ch not in "01" for ch in cleaned):
        raise ValueError("bitstring can only contain 0 and 1")
    return [1 if ch == "1" else 0 for ch in cleaned]


def text_to_ascii_bits(value: str) -> list[int]:
    data = str(value or "").encode("ascii", errors="replace")
    if not data:
        raise ValueError("ASCII text payload is empty")
    bits: list[int] = []
    for byte in data:
        bits.extend((byte >> shift) & 1 for shift in range(7, -1, -1))
    return bits


def parse_tone_symbols(value: str, m_value: int) -> list[int]:
    normalized = str(value or "").replace(",", " ")
    if not normalized.strip():
        raise ValueError("tone symbol payload is empty")
    symbols: list[int] = []
    for token in normalized.split():
        try:
            symbol = int(token)
        except ValueError as exc:
            raise ValueError("tone symbols must be whole numbers") from exc
        if symbol < 0 or symbol >= m_value:
            raise ValueError(f"tone symbols must be between 0 and {m_value - 1}")
        symbols.append(symbol)
    return symbols


def bits_to_symbols(bits: list[int], k: int) -> list[int]:
    padded = list(bits)
    remainder = len(padded) % k
    if remainder:
        padded.extend([0] * (k - remainder))
    symbols: list[int] = []
    for index in range(0, len(padded), k):
        value = 0
        for bit in padded[index : index + k]:
            value = (value << 1) | int(bit)
        symbols.append(value)
    return symbols


def gray_map(value: int) -> int:
    return value ^ (value >> 1)


def ensure_sps(fs: int, baud: float) -> int:
    sps = int(round(fs / baud))
    if sps <= 0:
        raise ValueError("Invalid sample rate and baud combination")
    return sps


def rms(signal: list[float]) -> float:
    if not signal:
        return 0.0
    return math.sqrt(sum(sample * sample for sample in signal) / len(signal))


def synth_2fsk(bits: list[int], fs: int, baud: float, fc: float, exc_pp: float, amp: float) -> list[float]:
    sps = ensure_sps(fs, baud)
    f0 = fc - exc_pp / 2.0
    f1 = fc + exc_pp / 2.0
    if f0 <= 0 or f1 <= 0:
        raise ValueError("FSK frequencies must be greater than 0 Hz")
    if f0 >= fs / 2 or f1 >= fs / 2:
        raise ValueError("FSK frequencies must be below Nyquist")

    output: list[float] = []
    output_extend = output.extend
    phase = 0.0
    two_pi = 2.0 * math.pi
    for bit in bits:
        frequency = f1 if bit else f0
        omega = two_pi * frequency / fs
        output_extend([amp * math.cos(phase + omega * n) for n in range(sps)])
        phase = (phase + omega * sps) % (two_pi * 1e6)
    return output


def synth_mfsk_symbols(symbols: list[int], fs: int, baud: float, fc: float, spacing: float, m_value: int, amp: float) -> list[float]:
    sps = ensure_sps(fs, baud)
    output: list[float] = []
    output_extend = output.extend
    phase = 0.0
    two_pi = 2.0 * math.pi
    midpoint = (m_value - 1) / 2.0
    for symbol in symbols:
        frequency = fc + (float(symbol) - midpoint) * spacing
        if frequency <= 0 or frequency >= fs / 2:
            raise ValueError("MFSK tone out of range. Adjust centre, spacing, M, or sample rate.")
        omega = two_pi * frequency / fs
        output_extend([amp * math.cos(phase + omega * n) for n in range(sps)])
        phase = (phase + omega * sps) % (two_pi * 1e6)
    return output


def synth_mfsk(bits: list[int], fs: int, baud: float, fc: float, spacing: float, m_value: int, amp: float) -> list[float]:
    if not is_pow2(m_value):
        raise ValueError("bit/ASCII MFSK requires a power-of-two M; use symbol payload for numbered tones")
    symbols = bits_to_symbols(bits, int(math.log2(m_value)))
    return synth_mfsk_symbols(symbols, fs, baud, fc, spacing, m_value, amp)


def synth_mpsk(bits: list[int], fs: int, baud: float, fc: float, m_value: int, amp: float, gray: bool) -> list[float]:
    if not is_pow2(m_value):
        raise ValueError("M must be a power of two")
    if fc <= 0 or fc >= fs / 2:
        raise ValueError("Carrier must be in range (0, fs/2)")
    symbols = bits_to_symbols(bits, int(math.log2(m_value)))
    sps = ensure_sps(fs, baud)
    omega = 2.0 * math.pi * fc / fs
    base_cos = [math.cos(omega * n) for n in range(sps)]
    base_sin = [math.sin(omega * n) for n in range(sps)]
    output: list[float] = []
    output_extend = output.extend
    for symbol in symbols:
        mapped = gray_map(symbol) if gray else symbol
        phi = 2.0 * math.pi * (float(mapped) / m_value)
        c = math.cos(phi)
        s = math.sin(phi)
        output_extend([amp * (base_cos[n] * c - base_sin[n] * s) for n in range(sps)])
    return output


def apply_fade(signal: list[float], fs: int, fade_ms: float) -> list[float]:
    if fade_ms <= 0 or not signal:
        return signal
    count = min(int(round(fs * fade_ms / 1000.0)), len(signal))
    if count <= 1:
        return signal
    output = list(signal)
    for index in range(count):
        factor = index / (count - 1)
        output[index] *= factor
        output[-index - 1] *= factor
    return output


def add_silence(signal: list[float], fs: int, pre_s: float, post_s: float) -> list[float]:
    pre = int(round(fs * max(0.0, pre_s)))
    post = int(round(fs * max(0.0, post_s)))
    if pre == 0 and post == 0:
        return signal
    return [0.0] * pre + signal + [0.0] * post


def apply_impairments(signal: list[float], fs: int, seed: int, midband_hz: float, impairments: Impairments) -> list[float]:
    if not impairments.enable:
        return signal
    generator = random.Random((seed + impairments.noise_seed_off) & 0xFFFFFFFF)
    output = list(signal)
    signal_rms = max(1e-9, rms(output))

    depth = max(0.0, min(1.0, impairments.fade_depth))
    rate = max(0.0, impairments.fade_rate_hz)
    floor = max(0.0, min(1.0, impairments.fade_floor))
    if depth > 0 and rate > 0:
        segment_len = max(1, int(fs / rate))
        index = 0
        a0 = floor + (1.0 - floor) * (1.0 - depth + depth * generator.random())
        while index < len(output):
            a1 = floor + (1.0 - floor) * (1.0 - depth + depth * generator.random())
            length = min(segment_len, len(output) - index)
            for offset in range(length):
                mix = offset / max(1, length - 1)
                output[index + offset] *= a0 + (a1 - a0) * mix
            index += length
            a0 = a1

    interferers = max(0, min(8, int(impairments.interferers)))
    if interferers > 0 and impairments.interference_percent > 0:
        strength = max(0.0, min(100.0, impairments.interference_percent)) / 100.0
        base_level_dbc = -52.0 + strength * 24.0
        signal_len = len(output)
        for interferer_index in range(interferers):
            min_offset = max(80.0, impairments.int_max_off_hz * 0.18)
            direction = -1.0 if generator.random() < 0.5 else 1.0
            offset = direction * (min_offset + generator.random() * max(0.0, impairments.int_max_off_hz - min_offset))
            frequency = max(1.0, min(fs / 2.0 - 1.0, midband_hz + offset))
            phase = generator.random() * 2.0 * math.pi
            omega = 2.0 * math.pi * frequency / fs
            level_dbc = base_level_dbc - interferer_index * 6.0 - generator.random() * 3.0
            interferer_amp = signal_rms * (10.0 ** (level_dbc / 20.0))
            burst_count = 1 + (1 if strength > 0.65 and generator.random() < 0.25 else 0)
            for _ in range(burst_count):
                burst_len = int(fs * (0.035 + generator.random() * 0.09))
                burst_len = min(signal_len, max(1, burst_len))
                start = generator.randrange(max(1, signal_len - burst_len + 1))
                for offset_index in range(burst_len):
                    index = start + offset_index
                    edge = min(offset_index, burst_len - offset_index - 1)
                    fade_samples = max(1, min(int(fs * 0.012), burst_len // 4))
                    envelope = min(1.0, edge / fade_samples)
                    output[index] += envelope * interferer_amp * math.cos(omega * index + phase)

    snr_db = max(0.0, min(60.0, impairments.snr_db))
    noise_std = signal_rms / (10.0 ** (snr_db / 20.0))
    if noise_std > 0:
        for index in range(len(output)):
            output[index] += generator.gauss(0.0, noise_std)

    impulse_prob = max(0.0, min(0.02, impairments.impulse_prob))
    if impulse_prob > 0 and impairments.impulse_level_rms > 0:
        burst_len = max(1, int(round(fs * (max(1.0, impairments.impulse_len_ms) / 1000.0))))
        index = 0
        while index < len(output):
            if generator.random() < impulse_prob:
                length = min(burst_len, len(output) - index)
                for offset in range(length):
                    output[index + offset] += impairments.impulse_level_rms * signal_rms * generator.gauss(0.0, 1.0)
                index += length
            else:
                index += 1
    return output


def synth_multitone(config: SignalConfig, payload_bits: list[int] | None) -> list[float]:
    sps = ensure_sps(config.fs, config.baud)
    total = config.symbols * sps
    output = [0.0] * total
    generator = random.Random(config.seed ^ 0xA5A5A5A5)
    per_amp = config.amp / max(1, config.mt_ncar)

    def take_bits(count: int, carrier_idx: int) -> list[int]:
        if payload_bits is None:
            return random_bits(count, (config.seed + carrier_idx * 101) & 0xFFFFFFFF)
        if len(payload_bits) >= count:
            return payload_bits[:count]
        repeats = int(math.ceil(count / len(payload_bits)))
        return (payload_bits * repeats)[:count]

    for carrier_idx in range(config.mt_ncar):
        fc = config.mt_start + carrier_idx * config.mt_spacing
        carrier_mode = config.mt_mod
        if carrier_mode == "mixed":
            carrier_mode = "psk" if generator.random() < config.mt_psk_share else "fsk"
        if carrier_mode == "fsk":
            tone = synth_2fsk(take_bits(config.symbols, carrier_idx), config.fs, config.baud, fc, config.mt_exc, per_amp)
        else:
            k = int(math.log2(config.mt_psk_m))
            tone = synth_mpsk(take_bits(config.symbols * k, carrier_idx), config.fs, config.baud, fc, config.mt_psk_m, per_amp, True)
        for index, sample in enumerate(tone):
            output[index] += sample
    return output


def estimate_midband(config: SignalConfig) -> float:
    if config.mode != "multitone":
        return config.fc
    return (config.mt_start + config.mt_start + (config.mt_ncar - 1) * config.mt_spacing) / 2.0


def validate_config(config: SignalConfig) -> None:
    if config.mode not in {"fsk", "mfsk", "psk", "multitone"}:
        raise ValueError("mode must be fsk, mfsk, psk, or multitone")
    if config.mode in {"mfsk", "psk"} and not is_pow2(config.m_value):
        if config.mode == "psk" or config.payload_mode not in {"random", "symbols"}:
            raise ValueError("PSK and bit/ASCII MFSK require a power-of-two M")
    if config.mode == "multitone":
        if config.mt_mod not in {"fsk", "psk", "mixed"}:
            raise ValueError("multitone mode must be fsk, psk, or mixed")
        if config.mt_mod in {"psk", "mixed"} and not is_pow2(config.mt_psk_m):
            raise ValueError("multitone PSK M must be a power of two")
        hi = config.mt_start + (config.mt_ncar - 1) * config.mt_spacing
        if config.mt_mod in {"psk", "mixed"} and hi >= config.fs / 2:
            raise ValueError("highest PSK carrier exceeds Nyquist")
        if config.mt_mod in {"fsk", "mixed"} and (config.mt_start - config.mt_exc / 2 <= 0 or hi + config.mt_exc / 2 >= config.fs / 2):
            raise ValueError("multitone FSK carriers exceed valid frequency range")


def build_signal(config: SignalConfig) -> list[float]:
    validate_config(config)
    validate_workload(config)
    if config.payload_mode == "ascii":
        payload_bits = text_to_ascii_bits(config.ascii_text)
    elif config.payload_mode == "bitstring":
        payload_bits = parse_bitstring(config.bitstring)
    else:
        payload_bits = None

    if config.mode == "multitone":
        signal = synth_multitone(config, payload_bits)
    elif config.mode == "mfsk" and config.payload_mode == "symbols":
        symbols = parse_tone_symbols(config.tone_symbols, config.m_value)
        signal = synth_mfsk_symbols(symbols, config.fs, config.baud, config.fc, config.spacing, config.m_value, config.amp)
    elif config.mode == "mfsk" and config.payload_mode == "random" and not is_pow2(config.m_value):
        generator = random.Random(config.seed & 0xFFFFFFFF)
        symbols = [generator.randrange(config.m_value) for _ in range(config.bits)]
        signal = synth_mfsk_symbols(symbols, config.fs, config.baud, config.fc, config.spacing, config.m_value, config.amp)
    else:
        bits = payload_bits if payload_bits is not None else random_bits(config.bits, config.seed)
        if config.mode == "fsk":
            signal = synth_2fsk(bits, config.fs, config.baud, config.fc, config.exc, config.amp)
        elif config.mode == "mfsk":
            signal = synth_mfsk(bits, config.fs, config.baud, config.fc, config.spacing, config.m_value, config.amp)
        else:
            signal = synth_mpsk(bits, config.fs, config.baud, config.fc, config.m_value, config.amp, config.gray)

    signal = apply_fade(signal, config.fs, config.fade_ms)
    signal = add_silence(signal, config.fs, config.pre, config.post)
    signal = apply_impairments(signal, config.fs, config.seed, estimate_midband(config), config.impairments or Impairments())
    if len(signal) > MAX_SAMPLES:
        raise ValueError(f"generated capture is too large ({len(signal)} samples); reduce bits/symbols or sample rate")
    return signal


def float_to_int16(signal: list[float]) -> bytes:
    peak = max((abs(sample) for sample in signal), default=0.0)
    scale = 32767.0 / (peak * 1.01) if peak > 0 else 32767.0
    frames = bytearray()
    for sample in signal:
        value = int(round(max(-1.0, min(1.0, sample * scale / 32767.0)) * 32767.0))
        frames.extend(value.to_bytes(2, byteorder="little", signed=True))
    return bytes(frames)


def wav_bytes(signal: list[float], fs: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(fs)
        wav_file.writeframes(float_to_int16(signal))
    return buffer.getvalue()


def decimate_time_series(signal: list[float], fs: int, target_points: int = 900) -> list[dict[str, float]]:
    if not signal:
        return []
    # Select both endpoints even when the sample count is not divisible by
    # target_points. Truncating a fixed stride used to hide the end of the capture.
    count = min(len(signal), target_points)
    indices = (i * (len(signal) - 1) // max(1, count - 1) for i in range(count))
    return [{"t": round(index / fs * 1000.0, 4), "v": round(signal[index], 6)} for index in indices]


def compute_spectrum(signal: list[float], fs: int) -> list[dict[str, float]]:
    if len(signal) < 64:
        return []
    fft_size = min(1024, 2 ** int(math.floor(math.log2(len(signal)))))
    start = max(0, (len(signal) - fft_size) // 2)
    segment = []
    for n in range(fft_size):
        window = 0.5 - 0.5 * math.cos(2.0 * math.pi * n / max(1, fft_size - 1))
        segment.append(signal[start + n] * window)
    magnitudes: list[float] = []
    for k in range(fft_size // 2 + 1):
        real = 0.0
        imag = 0.0
        for n, sample in enumerate(segment):
            angle = 2.0 * math.pi * k * n / fft_size
            real += sample * math.cos(angle)
            imag -= sample * math.sin(angle)
        magnitudes.append(math.sqrt(real * real + imag * imag))
    peak = max(magnitudes) or 1.0
    stride = max(1, len(magnitudes) // 600)
    return [
        {"f": round(k * fs / fft_size, 2), "db": round(20.0 * math.log10(max(magnitudes[k] / peak, 1e-6)), 2)}
        for k in range(0, len(magnitudes), stride)
    ]


def csv_preview_bytes(signal: list[float], fs: int, limit: int = 5000) -> bytes:
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(["sample_index", "time_ms", "amplitude"])
    for index, sample in enumerate(signal[:limit]):
        writer.writerow([index, f"{index * 1000 / fs:.9f}", f"{sample:.8f}"])
    return text.getvalue().encode("utf-8")


def parse_config(payload: dict[str, Any]) -> SignalConfig:
    fs = clamp_int(payload.get("fs"), 8_000, 192_000, 48_000)
    impairments = Impairments(
        enable=bool(payload.get("impair", False)),
        snr_db=clamp_float(payload.get("snr"), 0.0, 60.0, 60.0),
        fade_depth=clamp_float(payload.get("fadeDepth"), 0.0, 1.0, 0.0),
        fade_rate_hz=clamp_float(payload.get("fadeRate"), 0.0, 10.0, 0.0),
        fade_floor=clamp_float(payload.get("fadeFloor"), 0.0, 1.0, 1.0),
        interferers=clamp_int(payload.get("interferers"), 0, 8, 0),
        interference_percent=clamp_float(payload.get("interferencePercent"), 0.0, 100.0, 35.0),
        int_max_off_hz=clamp_float(payload.get("intMaxoff"), 0.0, fs / 3.0, 800.0),
        int_level_dbc=clamp_float(payload.get("intLevel"), -80.0, 0.0, -30.0),
        impulse_prob=clamp_float(payload.get("impProb"), 0.0, 0.02, 0.0),
        impulse_len_ms=clamp_float(payload.get("impLen"), 1.0, 100.0, 3.0),
        impulse_level_rms=clamp_float(payload.get("impLevel"), 0.0, 20.0, 3.0),
        noise_seed_off=clamp_int(payload.get("noiseSeedOff"), 0, 1_000_000, 1000),
    )
    return SignalConfig(
        mode=str(payload.get("mode", "fsk")).lower(),
        fs=fs,
        baud=clamp_float(payload.get("baud"), 1.0, fs / 2.0, 200.0),
        amp=clamp_float(payload.get("amp"), 0.0, 1.0, 0.9),
        seed=clamp_int(payload.get("seed"), 0, 2_147_483_647, 42),
        fade_ms=clamp_float(payload.get("fadeMs"), 0.0, 1000.0, 5.0),
        pre=clamp_float(payload.get("pre"), 0.0, 10.0, 0.15),
        post=clamp_float(payload.get("post"), 0.0, 10.0, 0.15),
        bits=clamp_int(payload.get("bits"), 1, 500_000, 2_000),
        payload_mode=str(payload.get("payloadMode", "random")).lower(),
        ascii_text=str(payload.get("asciiText", ""))[:10_000],
        bitstring=str(payload.get("bitstring", ""))[:200_000],
        tone_symbols=str(payload.get("toneSymbols", ""))[:200_000],
        fc=clamp_float(payload.get("fc"), 1.0, fs / 2.0 - 1.0, 1700.0),
        exc=clamp_float(payload.get("exc"), 1.0, fs / 2.0, 1000.0),
        m_value=clamp_int(payload.get("M"), 2, 256, 4),
        spacing=clamp_float(payload.get("spacing"), 1.0, fs / 2.0, 300.0),
        gray=bool(payload.get("gray", True)),
        symbols=clamp_int(payload.get("symbols"), 1, 200_000, 2_000),
        mt_ncar=clamp_int(payload.get("mtNcar"), 1, 64, 8),
        mt_start=clamp_float(payload.get("mtStart"), 1.0, fs / 2.0 - 1.0, 600.0),
        mt_spacing=clamp_float(payload.get("mtSpacing"), 1.0, fs / 2.0, 250.0),
        mt_exc=clamp_float(payload.get("mtExc"), 1.0, fs / 2.0, 120.0),
        mt_mod=str(payload.get("mtMod", "mixed")).lower(),
        mt_psk_m=clamp_int(payload.get("mtPskM"), 2, 256, 4),
        mt_psk_share=clamp_float(payload.get("mtPskShare"), 0.0, 1.0, 0.5),
        impairments=impairments,
    )



def validate_workload(config: SignalConfig) -> None:
    """Enforce the upstream capture limit before allocating a waveform."""
    if config.payload_mode not in {"random", "ascii", "bitstring", "symbols"}:
        raise ValueError("Unknown payload mode")
    if config.payload_mode == "symbols" and config.mode != "mfsk":
        raise ValueError("Numbered tone symbols require M-FSK mode")
    samples_per_symbol = ensure_sps(config.fs, config.baud)
    if config.mode == "multitone":
        symbol_count = config.symbols
    elif config.mode == "mfsk" and config.payload_mode == "symbols":
        symbol_count = len(parse_tone_symbols(config.tone_symbols, config.m_value))
    else:
        bit_count = config.bits
        if config.payload_mode == "ascii":
            bit_count = len(text_to_ascii_bits(config.ascii_text))
        elif config.payload_mode == "bitstring":
            bit_count = len(parse_bitstring(config.bitstring))
        symbol_count = bit_count
        if config.mode == "psk" or (config.mode == "mfsk" and is_pow2(config.m_value)):
            symbol_count = math.ceil(bit_count / int(math.log2(config.m_value)))
    samples = symbol_count * samples_per_symbol + round(config.fs * config.pre) + round(config.fs * config.post)
    if samples > MAX_SAMPLES:
        raise ValueError("Generated capture exceeds the 1,200,000-sample limit; reduce bits, symbols or duration")
    if config.mode == "multitone" and symbol_count * samples_per_symbol * config.mt_ncar > 20_000_000:
        raise ValueError("Multitone workload is too large; reduce carriers or symbols")


def pcm_wav_bytes(pcm: bytes, fs: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(fs)
        output.writeframes(pcm)
    return buffer.getvalue()
