#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cortador de Vídeos para o e-Proc (Poder Judiciário)
Divide vídeos para respeitar o limite de tamanho (ex.: 70 MB) ou duração máxima,
com sobreposição de contexto (padrão: 5 s) entre as partes.
Motor: FFmpeg  |  Interface: CustomTkinter

Dependência da interface:  pip install customtkinter

Principais garantias:
  - cada parte é conferida contra o limite; excedentes são sinalizadas no sumário e no aviso final;
  - no modo "Corte Preciso", o bitrate é limitado (CRF + maxrate) para caber no limite;
  - falhas aparecem no sumário e na mensagem final;
  - os widgets só são acessados pela thread principal;
  - o cancelamento interrompe o FFmpeg na hora e apaga o arquivo parcial;
  - a saída é sempre .mp4 com faststart (compatível com o e-Proc).
"""

import os
import sys
import json
import time
import ctypes
import shutil
import tempfile
import threading
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import List, Dict, Optional

import customtkinter as ctk

DEFAULT_MAX_MB = 65.0            # margem de segurança para o teto de 70 MB do e-Proc
DEFAULT_OVERLAP_SECONDS = 5.0    # sobreposição antes e depois
AUDIO_BITRATE = 128_000          # bps usado no re-encode
OUTPUT_EXT = ".mp4"
ICON_NAME = "icone.ico"          # ícone multi-size (janela, barra de tarefas e .exe)
APP_ID = "lakesis.cortadorvideos"

# ----------------------------------------------------------------------------
# Paleta (claro, escuro)
# ----------------------------------------------------------------------------
BG = ("#F1F5F9", "#0B1220")
CARD = ("#FFFFFF", "#111A2E")
CARD_ALT = ("#F8FAFC", "#16213A")
BORDER = ("#E2E8F0", "#1F2A44")
TEXT = ("#0F172A", "#E2E8F0")
MUTED = ("#64748B", "#94A3B8")
PRIMARY = ("#2563EB", "#3B82F6")
PRIMARY_HOVER = ("#1D4ED8", "#2563EB")
DANGER = ("#DC2626", "#EF4444")
DANGER_HOVER = ("#B91C1C", "#DC2626")
SUCCESS = ("#16A34A", "#22C55E")
WARN = ("#D97706", "#F59E0B")
NEUTRAL_BTN = ("#E2E8F0", "#1F2A44")
NEUTRAL_BTN_HOVER = ("#CBD5E1", "#2B3A5E")

ENGINE_COPY = "⚡ Corte Rápido"
ENGINE_REENCODE = "🎯 Corte Preciso"

FONT = "Segoe UI"


# ----------------------------------------------------------------------------
# Utilitários
# ----------------------------------------------------------------------------
def format_seconds(seconds: float) -> str:
    """Converte segundos em HH:MM:SS ou MM:SS.cc."""
    if seconds < 0:
        seconds = 0
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds - int(seconds)) * 100)
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}.{millis:02d}"


def format_size(bytes_val: int) -> str:
    if bytes_val >= 1024 ** 3:
        return f"{bytes_val / (1024 ** 3):.2f} GB"
    if bytes_val >= 1024 ** 2:
        return f"{bytes_val / (1024 ** 2):.2f} MB"
    if bytes_val >= 1024:
        return f"{bytes_val / 1024:.2f} KB"
    return f"{bytes_val} B"


def _no_window_flags() -> int:
    if sys.platform == "win32":
        return subprocess.CREATE_NO_WINDOW  # type: ignore
    return 0


def _base_dirs() -> List[str]:
    """Pastas onde procurar recursos: pacote do PyInstaller, pasta do .exe e pasta do script."""
    dirs: List[str] = []
    meipass = getattr(sys, "_MEIPASS", None)          # modo --onefile (pasta temporária)
    if meipass:
        dirs.append(meipass)
    if getattr(sys, "frozen", False):                  # executável (--onefile ou pasta)
        dirs.append(os.path.dirname(sys.executable))
    dirs.append(os.path.dirname(os.path.abspath(__file__)))
    return dirs


def resource_path(relative: str) -> str:
    """Caminho de um recurso embutido (funciona no script e no executável)."""
    for base in _base_dirs():
        candidate = os.path.join(base, relative)
        if os.path.exists(candidate):
            return candidate
    return os.path.join(_base_dirs()[0], relative)


def find_binary(binary_name: str) -> Optional[str]:
    """Procura ffmpeg/ffprobe embutido no app, ao lado dele e, por fim, no PATH."""
    relatives = (
        binary_name,
        f"{binary_name}.exe",
        os.path.join("bin", binary_name),
        os.path.join("bin", f"{binary_name}.exe"),
        os.path.join("ffmpeg", "bin", f"{binary_name}.exe"),
    )
    for base in _base_dirs():
        for rel in relatives:
            candidate = os.path.join(base, rel)
            if os.path.isfile(candidate):
                return candidate
    return shutil.which(binary_name)


def probe_video(file_path: str, ffprobe_bin: str) -> Dict:
    """Obtém metadados do vídeo com ffprobe."""
    cmd = [
        ffprobe_bin, "-v", "error",
        "-show_entries",
        "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json", file_path,
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace",
                         creationflags=_no_window_flags())
    if res.returncode != 0:
        raise RuntimeError(f"Erro ao analisar o vídeo com ffprobe: {res.stderr}")

    data = json.loads(res.stdout)
    fmt = data.get("format", {})
    duration = float(fmt.get("duration", 0.0) or 0.0)
    file_size = int(fmt.get("size", 0) or os.path.getsize(file_path))
    bitrate = int(fmt.get("bit_rate", 0) or 0)
    if bitrate <= 0 and duration > 0:
        bitrate = int((file_size * 8) / duration)

    video_stream = None
    audio_stream = None
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and not video_stream:
            video_stream = s
        elif s.get("codec_type") == "audio" and not audio_stream:
            audio_stream = s

    if duration <= 0:
        raise RuntimeError("Não foi possível determinar a duração do vídeo.")

    return {
        "duration": duration,
        "size": file_size,
        "bitrate": bitrate,
        "width": video_stream.get("width") if video_stream else None,
        "height": video_stream.get("height") if video_stream else None,
        "video_codec": video_stream.get("codec_name") if video_stream else "N/A",
        "audio_codec": audio_stream.get("codec_name") if audio_stream else "N/A",
    }


def calculate_segments(
    total_duration: float,
    total_size_bytes: int,
    mode: str,  # 'size' ou 'duration'
    max_size_bytes: int,
    max_duration_seconds: float,
    overlap_seconds: float = 5.0,
    safety_margin_percent: float = 0.05,
) -> List[Dict]:
    """
    Calcula os segmentos com sobreposição.
      início real = max(0, início nominal - overlap)  [exceto na primeira parte]
      fim real    = min(total, fim nominal + overlap) [exceto na última parte]
    """
    if total_duration <= 0:
        return []

    if mode == "duration":
        step = max(5.0, max_duration_seconds)
    else:
        avg_bytes_per_sec = total_size_bytes / total_duration if total_duration > 0 else 1
        target_effective_bytes = max_size_bytes * (1.0 - safety_margin_percent)
        max_file_duration = target_effective_bytes / avg_bytes_per_sec
        step = max(10.0, max_file_duration - (2 * overlap_seconds))

    segments = []
    current_nominal = 0.0
    part_idx = 1

    while current_nominal < total_duration:
        next_nominal = min(total_duration, current_nominal + step)

        if part_idx == 1:
            start_time = 0.0
            overlap_before = 0.0
        else:
            start_time = max(0.0, current_nominal - overlap_seconds)
            overlap_before = current_nominal - start_time

        if next_nominal >= total_duration:
            end_time = total_duration
            overlap_after = 0.0
        else:
            end_time = min(total_duration, next_nominal + overlap_seconds)
            overlap_after = end_time - next_nominal

        seg_duration = end_time - start_time
        est_size = int((seg_duration / total_duration) * total_size_bytes)

        segments.append({
            "part": part_idx,
            "start": start_time,
            "end": end_time,
            "duration": seg_duration,
            "nominal_start": current_nominal,
            "nominal_end": next_nominal,
            "overlap_before": overlap_before,
            "overlap_after": overlap_after,
            "estimated_size": est_size,
        })

        if next_nominal >= total_duration:
            break
        current_nominal = next_nominal
        part_idx += 1

    return segments


def target_video_bitrate(max_bytes: int, duration: float) -> int:
    """
    Teto de bitrate de vídeo (bps) para que a parte caiba em max_bytes.
    Reserva áudio e ~7% para contêiner/oscilações do rate control.
    """
    budget_bits = max_bytes * 8 * 0.93
    video_bps = budget_bits / max(duration, 1.0) - AUDIO_BITRATE
    return max(150_000, int(video_bps))


# ----------------------------------------------------------------------------
# Widgets auxiliares
# ----------------------------------------------------------------------------
class Card(ctk.CTkFrame):
    """Cartão com título, borda sutil e cantos arredondados."""

    def __init__(self, master, title: str, **kw):
        super().__init__(master, fg_color=CARD, corner_radius=14,
                         border_width=1, border_color=BORDER, **kw)
        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(FONT, 13, "bold"),
                     text_color=TEXT).pack(anchor="w", padx=18, pady=(14, 6))
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=18, pady=(0, 14))


class Stepper(ctk.CTkFrame):
    """Campo numérico com botões − / +. Substitui o Spinbox do ttk."""

    def __init__(self, master, variable: tk.StringVar, step: float, minimum: float,
                 maximum: float, command=None, width: int = 64):
        super().__init__(master, fg_color="transparent")
        self.var = variable
        self.step = step
        self.minimum = minimum
        self.maximum = maximum
        self.command = command

        self.btn_minus = ctk.CTkButton(self, text="−", width=30, height=30, corner_radius=8,
                                       fg_color=NEUTRAL_BTN, hover_color=NEUTRAL_BTN_HOVER,
                                       text_color=TEXT, command=lambda: self._bump(-1))
        self.entry = ctk.CTkEntry(self, textvariable=variable, width=width, height=30,
                                  justify="center", corner_radius=8)
        self.btn_plus = ctk.CTkButton(self, text="+", width=30, height=30, corner_radius=8,
                                      fg_color=NEUTRAL_BTN, hover_color=NEUTRAL_BTN_HOVER,
                                      text_color=TEXT, command=lambda: self._bump(1))
        self.btn_minus.pack(side="left")
        self.entry.pack(side="left", padx=4)
        self.btn_plus.pack(side="left")

        self.entry.bind("<FocusOut>", lambda e: self._notify())
        self.entry.bind("<Return>", lambda e: self._notify())

    def _bump(self, direction: int):
        try:
            value = float(self.var.get().replace(",", "."))
        except ValueError:
            value = self.minimum
        value = min(self.maximum, max(self.minimum, value + direction * self.step))
        self.var.set(f"{value:g}")
        self._notify()

    def _notify(self):
        if self.command:
            self.command()

    def set_enabled(self, enabled: bool):
        state = "normal" if enabled else "disabled"
        for w in (self.btn_minus, self.btn_plus, self.entry):
            w.configure(state=state)


class StatTile(ctk.CTkFrame):
    """Pequeno bloco com legenda e valor (metadados do vídeo)."""

    def __init__(self, master, caption: str):
        super().__init__(master, fg_color=CARD_ALT, corner_radius=10,
                         border_width=1, border_color=BORDER)
        ctk.CTkLabel(self, text=caption.upper(), font=ctk.CTkFont(FONT, 9, "bold"),
                     text_color=MUTED).pack(anchor="w", padx=12, pady=(8, 0))
        self.value = ctk.CTkLabel(self, text="—", font=ctk.CTkFont(FONT, 14, "bold"),
                                  text_color=TEXT)
        self.value.pack(anchor="w", padx=12, pady=(0, 8))

    def set(self, text: str):
        self.value.configure(text=text)


# ----------------------------------------------------------------------------
# Interface
# ----------------------------------------------------------------------------
class VideoCutterApp(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=BG)
        self.title("Lakesis - Cortador de Vídeos")
        self._fit_window()
        self._apply_icon()

        self.video_path = tk.StringVar()
        self.output_dir = tk.StringVar()
        self.split_mode = tk.StringVar(value="size")
        self.max_mb_var = tk.StringVar(value=f"{DEFAULT_MAX_MB:g}")
        self.max_duration_min_var = tk.StringVar(value="10")
        self.overlap_var = tk.StringVar(value=f"{DEFAULT_OVERLAP_SECONDS:g}")
        self.engine_var = tk.StringVar(value=ENGINE_COPY)

        self.video_info: Optional[Dict] = None
        self.calculated_segments: List[Dict] = []
        self.is_processing = False
        self.stop_requested = False

        self.ffmpeg_bin = find_binary("ffmpeg")
        self.ffprobe_bin = find_binary("ffprobe")

        self._build_ui()
        self._style_tree()
        self._check_ffmpeg_status()
        self._refresh_mode_widgets()

    # ---- tamanho da janela ----------------------------------------------------
    def _fit_window(self):
        """Ajusta a janela à tela (considerando a escala do Windows) e a centraliza."""
        try:
            scale = ctk.ScalingTracker.get_window_scaling(self)
        except Exception:
            scale = 1.0
        if not scale or scale <= 0:
            scale = 1.0

        # Dimensões da tela em "unidades do CustomTkinter" (já sem a escala)
        screen_w = self.winfo_screenwidth() / scale
        screen_h = self.winfo_screenheight() / scale

        # Folga para a barra de tarefas e a barra de título
        width = int(max(720, min(1040, screen_w - 40)))
        height = int(max(500, min(860, screen_h - 120)))

        # Posição em pixels reais (o CustomTkinter só escala largura e altura)
        x = int(max(0, (self.winfo_screenwidth() - width * scale) / 2))
        y = int(max(0, (self.winfo_screenheight() - height * scale) / 2 - 30))

        self.geometry(f"{width}x{height}+{x}+{y}")
        # Mínimo baixo: o corpo é rolável e o rodapé fica sempre visível
        self.minsize(min(760, width), min(520, height))

    # ---- ícone --------------------------------------------------------------
    def _apply_icon(self):
        """Aplica o .ico à janela e à barra de tarefas (Windows)."""
        if sys.platform != "win32":
            return
        # Faz o Windows tratar o app como programa próprio (ícone correto na barra de tarefas)
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass

        icon_path = resource_path(ICON_NAME)
        if not os.path.isfile(icon_path):
            return

        def _set():
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        # O CustomTkinter aplica o ícone padrão dele ~200 ms após criar a janela;
        # reaplicamos depois disso para o nosso prevalecer.
        self.after(300, _set)

    # ---- UI -----------------------------------------------------------------
    def _build_ui(self):
        # Cabeçalho
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(18, 8))

        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left")
        ctk.CTkLabel(titles, text="🎬  Divisor de Vídeos para juntada",
                     font=ctk.CTkFont(FONT, 22, "bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(titles,
                     text="Corte automático para cumprir o limite de 70 MB, com sobreposição de contexto entre as partes.",
                     font=ctk.CTkFont(FONT, 12), text_color=MUTED).pack(anchor="w", pady=(2, 0))

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right")
        self.theme_switch = ctk.CTkSwitch(right, text="Modo escuro", command=self._toggle_theme,
                                          font=ctk.CTkFont(FONT, 12), text_color=MUTED)
        if ctk.get_appearance_mode() == "Dark":
            self.theme_switch.select()
        self.theme_switch.pack(anchor="e")
        self.ffmpeg_badge = ctk.CTkLabel(right, text="", corner_radius=8,
                                         font=ctk.CTkFont(FONT, 11, "bold"),
                                         text_color="#FFFFFF", padx=10, pady=3)
        self.ffmpeg_badge.pack(anchor="e", pady=(6, 0))

        # Rodapé (progresso + botões) é empacotado ANTES do corpo, preso embaixo:
        # assim ele nunca é cortado, mesmo em janelas pequenas.
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=24, pady=(6, 18))

        # Corpo rolável: se a janela for menor que o conteúdo, aparece a barra de rolagem.
        body = ctk.CTkScrollableFrame(self, fg_color="transparent", corner_radius=0)
        body.pack(fill="both", expand=True, padx=(14, 14), pady=(0, 0))

        # 1. Arquivos
        files = Card(body, "1 · Arquivo de vídeo e destino")
        files.pack(fill="x", pady=(0, 12))
        fb = files.body
        fb.columnconfigure(1, weight=1)

        ctk.CTkLabel(fb, text="Vídeo original", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 12)).grid(row=0, column=0, sticky="w", padx=(0, 12), pady=5)
        ctk.CTkEntry(fb, textvariable=self.video_path, height=34, corner_radius=8,
                     placeholder_text="Selecione o arquivo de vídeo...").grid(row=0, column=1, sticky="ew", pady=5)
        ctk.CTkButton(fb, text="Selecionar vídeo…", width=150, height=34, corner_radius=8,
                      fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                      command=self._browse_video).grid(row=0, column=2, padx=(10, 0), pady=5)

        ctk.CTkLabel(fb, text="Pasta de saída", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 12)).grid(row=1, column=0, sticky="w", padx=(0, 12), pady=5)
        ctk.CTkEntry(fb, textvariable=self.output_dir, height=34, corner_radius=8,
                     placeholder_text="Pasta onde as partes serão gravadas...").grid(row=1, column=1, sticky="ew", pady=5)
        ctk.CTkButton(fb, text="Escolher pasta…", width=150, height=34, corner_radius=8,
                      fg_color=NEUTRAL_BTN, hover_color=NEUTRAL_BTN_HOVER, text_color=TEXT,
                      command=self._browse_output).grid(row=1, column=2, padx=(10, 0), pady=5)

        tiles = ctk.CTkFrame(fb, fg_color="transparent")
        tiles.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        self.tiles: Dict[str, StatTile] = {}
        for i, key in enumerate(("Duração", "Tamanho", "Resolução", "Bitrate", "Codec")):
            tiles.columnconfigure(i, weight=1, uniform="tiles")
            t = StatTile(tiles, key)
            t.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))
            self.tiles[key] = t

        # 2. Configuração
        cfg = Card(body, "2 · Critérios de divisão e sobreposição de contexto")
        cfg.pack(fill="x", pady=(0, 12))
        cb = cfg.body
        cb.columnconfigure(0, weight=1, uniform="cfg")
        cb.columnconfigure(2, weight=1, uniform="cfg")

        # Coluna esquerda
        col1 = ctk.CTkFrame(cb, fg_color="transparent")
        col1.grid(row=0, column=0, sticky="nsew")
        ctk.CTkLabel(col1, text="Modo de divisão", font=ctk.CTkFont(FONT, 12, "bold"),
                     text_color=TEXT).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))

        ctk.CTkRadioButton(col1, text="Por tamanho máximo (padrão e-Proc)", value="size",
                           variable=self.split_mode, command=self._on_mode_change,
                           font=ctk.CTkFont(FONT, 12)).grid(row=1, column=0, columnspan=3, sticky="w", pady=3)
        ctk.CTkLabel(col1, text="Limite por parte", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 12)).grid(row=2, column=0, sticky="w", padx=(26, 8), pady=(2, 8))
        self.step_mb = Stepper(col1, self.max_mb_var, step=1.0, minimum=1.0, maximum=500.0,
                               command=self._on_config_change)
        self.step_mb.grid(row=2, column=1, pady=(2, 8))
        ctk.CTkLabel(col1, text="MB  (recomendado 65)", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 11)).grid(row=2, column=2, sticky="w", padx=8, pady=(2, 8))

        ctk.CTkRadioButton(col1, text="Por duração fixa", value="duration",
                           variable=self.split_mode, command=self._on_mode_change,
                           font=ctk.CTkFont(FONT, 12)).grid(row=3, column=0, columnspan=3, sticky="w", pady=3)
        ctk.CTkLabel(col1, text="Duração máxima", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 12)).grid(row=4, column=0, sticky="w", padx=(26, 8), pady=(2, 0))
        self.step_dur = Stepper(col1, self.max_duration_min_var, step=1.0, minimum=0.1, maximum=120.0,
                                command=self._on_config_change)
        self.step_dur.grid(row=4, column=1, pady=(2, 0))
        ctk.CTkLabel(col1, text="minutos por parte", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 11)).grid(row=4, column=2, sticky="w", padx=8, pady=(2, 0))

        ctk.CTkFrame(cb, width=1, fg_color=BORDER).grid(row=0, column=1, sticky="ns", padx=20)

        # Coluna direita
        col2 = ctk.CTkFrame(cb, fg_color="transparent")
        col2.grid(row=0, column=2, sticky="nsew")
        ctk.CTkLabel(col2, text="Sobreposição de contexto", font=ctk.CTkFont(FONT, 12, "bold"),
                     text_color=TEXT).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        ctk.CTkLabel(col2, text="Tempo repetido nas pontas", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 12)).grid(row=1, column=0, sticky="w", padx=(0, 8))
        self.step_over = Stepper(col2, self.overlap_var, step=1.0, minimum=0.0, maximum=30.0,
                                 command=self._on_config_change, width=54)
        self.step_over.grid(row=1, column=1)
        ctk.CTkLabel(col2, text="s  (padrão 5)", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 11)).grid(row=1, column=2, sticky="w", padx=8)

        ctk.CTkLabel(col2,
                     text="💡 Os segundos finais da parte anterior e os iniciais da seguinte se repetem,\n"
                          "para não cortar falas importantes de depoimentos e oitivas.",
                     justify="left", text_color=PRIMARY, font=ctk.CTkFont(FONT, 11)
                     ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 10))

        ctk.CTkLabel(col2, text="Motor de corte", font=ctk.CTkFont(FONT, 12, "bold"),
                     text_color=TEXT).grid(row=3, column=0, columnspan=3, sticky="w", pady=(0, 6))
        self.engine_seg = ctk.CTkSegmentedButton(col2, values=[ENGINE_COPY, ENGINE_REENCODE],
                                                 variable=self.engine_var, command=self._on_engine_change,
                                                 font=ctk.CTkFont(FONT, 12))
        self.engine_seg.grid(row=4, column=0, columnspan=3, sticky="ew")
        self.engine_desc = ctk.CTkLabel(col2, text="", justify="left", text_color=MUTED,
                                        font=ctk.CTkFont(FONT, 11), wraplength=380)
        self.engine_desc.grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self._on_engine_change()

        # 3. Planejamento
        plan = Card(body, "3 · Planejamento das partes geradas")
        plan.pack(fill="x", pady=(0, 12))
        tree_wrap = ctk.CTkFrame(plan.body, fg_color=CARD_ALT, corner_radius=10,
                                 border_width=1, border_color=BORDER)
        tree_wrap.pack(fill="both", expand=True)

        columns = ("part", "start", "end", "duration", "overlap", "est_size")
        self.tree = ttk.Treeview(tree_wrap, columns=columns, show="headings",
                                 height=4, style="Lakesis.Treeview")
        for col, text, width in (
            ("part", "Parte", 70), ("start", "Tempo inicial", 110), ("end", "Tempo final", 110),
            ("duration", "Duração", 100), ("overlap", "Sobreposição", 190), ("est_size", "Tamanho estimado", 130),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="center")
        tree_scroll = ctk.CTkScrollbar(tree_wrap, orientation="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        tree_scroll.pack(side="right", fill="y", padx=4, pady=6)

        # 4. Execução
        exec_card = ctk.CTkFrame(footer, fg_color=CARD, corner_radius=14,
                                 border_width=1, border_color=BORDER)
        exec_card.pack(fill="x")
        top = ctk.CTkFrame(exec_card, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 6))
        self.status_lbl = ctk.CTkLabel(top, text="Pronto para iniciar.", text_color=TEXT,
                                       font=ctk.CTkFont(FONT, 12), anchor="w")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.pct_lbl = ctk.CTkLabel(top, text="0%", text_color=MUTED,
                                    font=ctk.CTkFont(FONT, 12, "bold"))
        self.pct_lbl.pack(side="right")

        self.progress_bar = ctk.CTkProgressBar(exec_card, height=10, corner_radius=6,
                                               progress_color=PRIMARY)
        self.progress_bar.set(0)
        self.progress_bar.pack(fill="x", padx=18, pady=(0, 10))

        btns = ctk.CTkFrame(exec_card, fg_color="transparent")
        btns.pack(fill="x", padx=18, pady=(0, 14))

        self.btn_recalc = ctk.CTkButton(btns, text="↻  Recalcular partes", width=160, height=38,
                                        corner_radius=10, fg_color=NEUTRAL_BTN,
                                        hover_color=NEUTRAL_BTN_HOVER, text_color=TEXT,
                                        command=self._recalculate_segments)
        self.btn_recalc.pack(side="left")

        self.btn_start = ctk.CTkButton(btns, text="▶  Iniciar corte", width=180, height=38,
                                       corner_radius=10, fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                                       font=ctk.CTkFont(FONT, 13, "bold"),
                                       command=self._start_processing)
        self.btn_start.pack(side="right")

        self.btn_stop = ctk.CTkButton(btns, text="Cancelar", width=110, height=38, corner_radius=10,
                                      fg_color=DANGER, hover_color=DANGER_HOVER, state="disabled",
                                      command=self._stop_processing)
        self.btn_stop.pack(side="right", padx=8)

        self.btn_open_folder = ctk.CTkButton(btns, text="📂  Abrir pasta", width=130, height=38,
                                             corner_radius=10, fg_color=NEUTRAL_BTN,
                                             hover_color=NEUTRAL_BTN_HOVER, text_color=TEXT,
                                             state="disabled", command=self._open_output_folder)
        self.btn_open_folder.pack(side="right", padx=(0, 8))

    # ---- tema / estilo ------------------------------------------------------
    def _style_tree(self):
        dark = ctk.get_appearance_mode() == "Dark"
        bg = "#16213A" if dark else "#F8FAFC"
        fg = "#E2E8F0" if dark else "#0F172A"
        head_bg = "#1F2A44" if dark else "#E2E8F0"
        sel = "#2563EB"
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Lakesis.Treeview", background=bg, fieldbackground=bg, foreground=fg,
                        rowheight=30, borderwidth=0, font=(FONT, 10))
        style.configure("Lakesis.Treeview.Heading", background=head_bg, foreground=fg,
                        relief="flat", font=(FONT, 10, "bold"), padding=6)
        style.map("Lakesis.Treeview", background=[("selected", sel)],
                  foreground=[("selected", "#FFFFFF")])
        style.map("Lakesis.Treeview.Heading", background=[("active", head_bg)])
        self.tree.tag_configure("odd", background=("#1B2742" if dark else "#F1F5F9"))
        self.tree.tag_configure("even", background=bg)

    def _toggle_theme(self):
        ctk.set_appearance_mode("Dark" if self.theme_switch.get() else "Light")
        self.after(50, self._style_tree)

    def _on_engine_change(self, _value=None):
        if self.engine_var.get() == ENGINE_COPY:
            self.engine_desc.configure(
                text="Stream copy: instantâneo e sem perda de qualidade, mas os cortes se alinham "
                     "aos quadros-chave e o tamanho final é apenas estimado.")
        else:
            self.engine_desc.configure(
                text="Re-encode H.264/AAC: cortes exatos e bitrate limitado para caber no tamanho "
                     "máximo. Mais lento.")

    def _on_mode_change(self):
        self._refresh_mode_widgets()
        self._on_config_change()

    def _refresh_mode_widgets(self):
        by_size = self.split_mode.get() == "size"
        self.step_mb.set_enabled(by_size)
        self.step_dur.set_enabled(not by_size)

    def _set_status(self, text: str, color=TEXT):
        self.status_lbl.configure(text=text, text_color=color)

    def _check_ffmpeg_status(self):
        if not self.ffmpeg_bin or not self.ffprobe_bin:
            faltando = [n for n, b in (("ffmpeg", self.ffmpeg_bin), ("ffprobe", self.ffprobe_bin)) if not b]
            self.ffmpeg_badge.configure(
                text=f"⚠ Não encontrado: {', '.join(faltando)}", fg_color=DANGER)
            self._set_status("Coloque os executáveis do FFmpeg na pasta deste script ou instale no PATH.", DANGER)
        else:
            self.ffmpeg_badge.configure(text="✓ FFmpeg detectado", fg_color=SUCCESS)

    # ---- arquivos -----------------------------------------------------------
    def _browse_video(self):
        filename = filedialog.askopenfilename(
            title="Selecione o vídeo a ser cortado",
            filetypes=[
                ("Arquivos de Vídeo", "*.mp4 *.mkv *.avi *.mov *.wmv *.flv *.webm *.ts *.m4v"),
                ("Todos os Arquivos", "*.*"),
            ],
        )
        if not filename:
            return
        self.video_path.set(filename)
        self.output_dir.set(os.path.join(os.path.dirname(filename), "partes_eproc"))
        self._load_video_metadata(filename)

    def _browse_output(self):
        folder = filedialog.askdirectory(title="Selecione a pasta de saída para as partes")
        if folder:
            self.output_dir.set(folder)

    def _load_video_metadata(self, file_path: str):
        if not self.ffprobe_bin:
            messagebox.showerror("FFprobe Ausente",
                                 "O ffprobe não foi encontrado. Instale o FFmpeg ou coloque o ffprobe junto deste aplicativo.")
            return
        try:
            self._set_status("Analisando metadados do vídeo...")
            self.update_idletasks()
            self.video_info = probe_video(file_path, self.ffprobe_bin)

            vi = self.video_info
            res_str = f"{vi['width']}×{vi['height']}" if vi["width"] else "N/A"
            self.tiles["Duração"].set(format_seconds(vi["duration"]))
            self.tiles["Tamanho"].set(format_size(vi["size"]))
            self.tiles["Resolução"].set(res_str)
            self.tiles["Bitrate"].set(f"~{vi['bitrate'] / 1_000_000:.1f} Mbps")
            self.tiles["Codec"].set(f"{vi['video_codec']} / {vi['audio_codec']}")
            self._recalculate_segments()
            self._set_status("Metadados carregados com sucesso.")
        except Exception as e:
            self.video_info = None
            for t in self.tiles.values():
                t.set("—")
            messagebox.showerror("Erro ao analisar vídeo", f"Não foi possível ler as informações do vídeo:\n{e}")
            self._set_status("Erro ao carregar vídeo.", DANGER)

    # ---- leitura segura dos campos -----------------------------------------
    @staticmethod
    def _read_float(var: tk.Variable, label: str, minimum: float) -> float:
        try:
            value = float(str(var.get()).strip().replace(",", "."))
        except ValueError:
            raise ValueError(f"Valor inválido no campo '{label}'.")
        if value < minimum:
            raise ValueError(f"O campo '{label}' deve ser maior ou igual a {minimum:g}.")
        return value

    def _read_config(self) -> Dict:
        """Lê todos os campos (somente na thread principal)."""
        return {
            "mode": self.split_mode.get(),
            "max_mb": self._read_float(self.max_mb_var, "Limite por parte (MB)", 1.0),
            "max_dur_min": self._read_float(self.max_duration_min_var, "Duração máxima (min)", 0.1),
            "overlap": self._read_float(self.overlap_var, "Sobreposição (s)", 0.0),
            "copy_mode": self.engine_var.get() == ENGINE_COPY,
        }

    # ---- planejamento -------------------------------------------------------
    def _on_config_change(self):
        if self.video_info and not self.is_processing:
            self._recalculate_segments()

    def _recalculate_segments(self) -> bool:
        if not self.video_info:
            return False
        try:
            cfg = self._read_config()
        except ValueError as e:
            self._set_status(f"⚠ {e}", WARN)
            return False

        self.calculated_segments = calculate_segments(
            total_duration=self.video_info["duration"],
            total_size_bytes=self.video_info["size"],
            mode=cfg["mode"],
            max_size_bytes=int(cfg["max_mb"] * 1024 * 1024),
            max_duration_seconds=cfg["max_dur_min"] * 60.0,
            overlap_seconds=cfg["overlap"],
        )

        for item in self.tree.get_children():
            self.tree.delete(item)

        for i, seg in enumerate(self.calculated_segments):
            ov_parts = []
            if seg["overlap_before"] > 0:
                ov_parts.append(f"-{seg['overlap_before']:.0f}s antes")
            if seg["overlap_after"] > 0:
                ov_parts.append(f"+{seg['overlap_after']:.0f}s depois")
            ov_str = " & ".join(ov_parts) if ov_parts else "Nenhuma"

            self.tree.insert("", tk.END, tags=("odd" if i % 2 else "even",), values=(
                f"Parte {seg['part']:02d}",
                format_seconds(seg["start"]),
                format_seconds(seg["end"]),
                format_seconds(seg["duration"]),
                ov_str,
                format_size(seg["estimated_size"]),
            ))

        self._set_status(
            f"Planejamento calculado: o vídeo será dividido em {len(self.calculated_segments)} parte(s).")
        return True

    # ---- execução -----------------------------------------------------------
    @staticmethod
    def _part_filename(base_name: str, part_num: int, total_parts: int) -> str:
        return f"{base_name}_Parte_{part_num:02d}_de_{total_parts:02d}{OUTPUT_EXT}"

    def _start_processing(self):
        if self.is_processing:
            return
        if not self.ffmpeg_bin:
            messagebox.showerror("FFmpeg Não Encontrado", "O executável ffmpeg não foi localizado no sistema.")
            return

        video_file = self.video_path.get().strip()
        if not video_file or not os.path.isfile(video_file):
            messagebox.showwarning("Aviso", "Por favor, selecione um arquivo de vídeo válido primeiro.")
            return
        if not self.video_info:
            self._load_video_metadata(video_file)
            if not self.video_info:
                return

        # Sempre recalcula com os valores atuais dos campos
        try:
            cfg = self._read_config()
        except ValueError as e:
            messagebox.showwarning("Configuração inválida", str(e))
            return
        if not self._recalculate_segments() or not self.calculated_segments:
            messagebox.showwarning("Aviso", "Nenhuma parte calculada para corte.")
            return

        out_dir = self.output_dir.get().strip()
        if not out_dir:
            out_dir = os.path.join(os.path.dirname(video_file), "partes_eproc")
            self.output_dir.set(out_dir)

        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as e:
            messagebox.showerror("Erro de Diretório", f"Não foi possível criar a pasta de saída:\n{e}")
            return

        base_name = os.path.splitext(os.path.basename(video_file))[0]
        total_parts = len(self.calculated_segments)

        # Aviso antes de sobrescrever arquivos existentes
        existentes = [
            self._part_filename(base_name, s["part"], total_parts)
            for s in self.calculated_segments
            if os.path.exists(os.path.join(out_dir, self._part_filename(base_name, s["part"], total_parts)))
        ]
        if existentes:
            if not messagebox.askyesno(
                "Arquivos existentes",
                f"{len(existentes)} arquivo(s) com o mesmo nome já existem na pasta de saída e serão "
                f"SOBRESCRITOS.\n\nDeseja continuar?"
            ):
                return

        worker_cfg = {
            "video_file": video_file,
            "out_dir": out_dir,
            "base_name": base_name,
            "segments": [dict(s) for s in self.calculated_segments],
            "info": dict(self.video_info),
            "max_mb": cfg["max_mb"],
            "max_bytes": int(cfg["max_mb"] * 1024 * 1024),
            "overlap": cfg["overlap"],
            "copy_mode": cfg["copy_mode"],
            "ffmpeg": self.ffmpeg_bin,
        }

        self.is_processing = True
        self.stop_requested = False
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.btn_recalc.configure(state="disabled")
        self.btn_open_folder.configure(state="disabled")
        self.progress_bar.set(0)
        self.pct_lbl.configure(text="0%")

        threading.Thread(target=self._worker_process, args=(worker_cfg,), daemon=True).start()

    def _stop_processing(self):
        if self.is_processing and messagebox.askyesno(
                "Confirmar", "Deseja realmente cancelar o corte dos vídeos em andamento?"):
            self.stop_requested = True
            self._set_status("Cancelando processo...", WARN)

    # ---- thread de trabalho (não toca em widgets, só via self.after) ---------
    def _build_cmd(self, cfg: Dict, seg: Dict, out_path: str, reencode: bool) -> List[str]:
        cmd = [
            cfg["ffmpeg"], "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-ss", f"{seg['start']:.3f}", "-i", cfg["video_file"],
            "-t", f"{seg['duration']:.3f}",
            "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
        ]
        if not reencode:
            cmd += ["-c", "copy"]
        else:
            vbps = target_video_bitrate(cfg["max_bytes"], seg["duration"])
            cmd += [
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-maxrate", str(vbps), "-bufsize", str(vbps * 2),
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", str(AUDIO_BITRATE // 1000) + "k",
            ]
        cmd += ["-avoid_negative_ts", "make_zero", "-movflags", "+faststart", out_path]
        return cmd

    def _run_ffmpeg(self, cmd: List[str], out_path: str):
        """Executa o FFmpeg permitindo cancelamento imediato. Retorna (ok, mensagem_de_erro)."""
        with tempfile.TemporaryFile() as errf:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=errf,
                                    creationflags=_no_window_flags())
            while proc.poll() is None:
                if self.stop_requested:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    break
                time.sleep(0.2)

            errf.seek(0)
            err = errf.read().decode("utf-8", errors="replace").strip()
            rc = proc.returncode

        if self.stop_requested:
            self._remove_quietly(out_path)
            return False, "cancelado"
        if rc != 0:
            self._remove_quietly(out_path)
            last_line = err.splitlines()[-1] if err else f"código {rc}"
            return False, last_line
        if not os.path.isfile(out_path) or os.path.getsize(out_path) == 0:
            self._remove_quietly(out_path)
            return False, "arquivo de saída vazio"
        return True, ""

    @staticmethod
    def _remove_quietly(path: str):
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass

    def _worker_process(self, cfg: Dict):
        segments = cfg["segments"]
        total_parts = len(segments)
        info = cfg["info"]
        max_bytes = cfg["max_bytes"]

        report_lines = [
            "=" * 60,
            "CERTIDÃO / SUMÁRIO DE DIVISÃO DE VÍDEO PARA O E-PROC",
            "=" * 60,
            f"Arquivo Original: {os.path.basename(cfg['video_file'])}",
            f"Duração Total: {format_seconds(info['duration'])}",
            f"Tamanho Original: {format_size(info['size'])}",
            f"Limite Configurado: {cfg['max_mb']:g} MB (Teto e-Proc: 70 MB)",
            f"Sobreposição de Contexto: {cfg['overlap']:g} segundos antes e depois",
            f"Motor: {'Stream Copy' if cfg['copy_mode'] else 'Re-encode H.264/AAC'}",
            f"Total de Partes Planejadas: {total_parts}",
            "-" * 60,
        ]

        ok_parts: List[int] = []
        failed_parts: List[int] = []
        oversize_parts: List[int] = []

        for i, seg in enumerate(segments):
            if self.stop_requested:
                break

            part_num = seg["part"]
            part_filename = self._part_filename(cfg["base_name"], part_num, total_parts)
            part_out_path = os.path.join(cfg["out_dir"], part_filename)

            self._update_status(f"Processando Parte {part_num} de {total_parts}...", (i / total_parts) * 100)

            reencode = not cfg["copy_mode"]
            ok, err = self._run_ffmpeg(self._build_cmd(cfg, seg, part_out_path, reencode), part_out_path)

            # Stream copy pode falhar se o codec não cabe em MP4: tenta recodificar só esta parte
            fallback_note = ""
            if not ok and not self.stop_requested and not reencode:
                self._update_status(f"Parte {part_num}: cópia direta falhou, recodificando...",
                                    (i / total_parts) * 100)
                ok, err = self._run_ffmpeg(self._build_cmd(cfg, seg, part_out_path, True), part_out_path)
                if ok:
                    fallback_note = " [recodificada: cópia direta incompatível]"

            if self.stop_requested:
                break

            if not ok:
                failed_parts.append(part_num)
                report_lines.append(f"Parte {part_num:02d}: ✗ FALHOU ({err})")
                continue

            final_size = os.path.getsize(part_out_path)
            ok_parts.append(part_num)
            line = (
                f"Parte {part_num:02d}: {part_filename} | Início: {format_seconds(seg['start'])} | "
                f"Fim: {format_seconds(seg['end'])} | Duração: {format_seconds(seg['duration'])} | "
                f"Tamanho: {format_size(final_size)}{fallback_note}"
            )
            if final_size > max_bytes:
                oversize_parts.append(part_num)
                line += f"  ⚠ EXCEDE O LIMITE de {cfg['max_mb']:g} MB"
            report_lines.append(line)

        stopped = self.stop_requested
        report_lines.append("-" * 60)
        report_lines.append(
            f"Resultado: {len(ok_parts)} de {total_parts} parte(s) geradas; "
            f"{len(failed_parts)} falha(s); {len(oversize_parts)} acima do limite."
        )
        if stopped:
            report_lines.append("PROCESSO INTERROMPIDO PELO USUÁRIO — sumário parcial.")
        elif not failed_parts and not oversize_parts:
            report_lines.append("Pronto para juntada na certidão do e-Proc.")
        else:
            report_lines.append("ATENÇÃO: há partes com falha ou acima do limite; não juntar sem corrigir.")
        report_lines.append("=" * 60)

        summary_path = os.path.join(cfg["out_dir"], "sumario_anexacao_eproc.txt")
        summary_error = ""
        try:
            with open(summary_path, "w", encoding="utf-8") as f:
                f.write("\n".join(report_lines))
        except OSError as e:
            summary_error = str(e)

        self._on_worker_finished(total_parts, ok_parts, failed_parts, oversize_parts, stopped, summary_error)

    # ---- callbacks para a thread principal ----------------------------------
    def _update_status(self, text: str, progress: Optional[float] = None):
        def _apply():
            self._set_status(text)
            if progress is not None:
                self.progress_bar.set(progress / 100.0)
                self.pct_lbl.configure(text=f"{progress:.0f}%")
        self.after(0, _apply)

    def _on_worker_finished(self, total_parts: int, ok_parts: List[int], failed_parts: List[int],
                            oversize_parts: List[int], was_stopped: bool, summary_error: str):
        def _apply():
            self.is_processing = False
            self.btn_start.configure(state="normal")
            self.btn_stop.configure(state="disabled")
            self.btn_recalc.configure(state="normal")
            self.btn_open_folder.configure(state="normal")

            fmt = lambda parts: ", ".join(f"{p:02d}" for p in parts)
            extra = f"\n\nNão foi possível gravar o sumário: {summary_error}" if summary_error else ""

            if was_stopped:
                self._set_status("Processamento cancelado pelo usuário.", WARN)
                messagebox.showinfo("Cancelado",
                                    f"O corte foi interrompido. {len(ok_parts)} parte(s) já concluída(s) "
                                    f"permanecem na pasta de saída.{extra}")
                return

            self.progress_bar.set(1)
            self.pct_lbl.configure(text="100%")
            if failed_parts or oversize_parts:
                msg = [f"{len(ok_parts)} de {total_parts} parte(s) geradas."]
                if failed_parts:
                    msg.append(f"Falharam: parte(s) {fmt(failed_parts)}.")
                if oversize_parts:
                    msg.append(f"Acima do limite: parte(s) {fmt(oversize_parts)}. "
                               f"Reduza o limite por parte ou use o 'Corte Preciso'.")
                msg.append("Consulte 'sumario_anexacao_eproc.txt'.")
                self._set_status("Concluído com problemas — verifique o sumário.", WARN)
                messagebox.showwarning("Concluído com ressalvas", "\n".join(msg) + extra)
            else:
                self._set_status(f"Concluído com sucesso! {len(ok_parts)} de {total_parts} partes geradas.", SUCCESS)
                messagebox.showinfo(
                    "Corte Concluído",
                    f"Todas as {len(ok_parts)} partes foram geradas, dentro do limite, na pasta:\n"
                    f"{self.output_dir.get()}\n\n"
                    f"Um sumário ('sumario_anexacao_eproc.txt') foi criado para facilitar a juntada no e-Proc.{extra}"
                )
        self.after(0, _apply)

    def _open_output_folder(self):
        folder = self.output_dir.get()
        if os.path.isdir(folder):
            if sys.platform == "win32":
                os.startfile(folder)  # type: ignore
            elif sys.platform == "darwin":
                subprocess.run(["open", folder])
            else:
                subprocess.run(["xdg-open", folder])
        else:
            messagebox.showwarning("Aviso", "Pasta de saída não encontrada.")


def main():
    app = VideoCutterApp()
    app.mainloop()


if __name__ == "__main__":
    main()