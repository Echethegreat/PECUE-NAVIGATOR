
#!/usr/bin/env python3

"""
PECuE Navigator - Accessible File Navigation System
"""

import os
import sys
import math
import struct
import wave
import pathlib
import threading
import queue
import subprocess
import time
from typing import List, Optional, Tuple

# Third-party imports
try:
    import pygame.mixer as mixer
except ImportError:
    print("Error: pygame is required. Install with: pip install pygame")
    sys.exit(1)

try:
    import pyttsx3
except ImportError:
    print("Error: pyttsx3 is required. Install with: pip install pyttsx3")
    sys.exit(1)

from tkinter import (
    Frame, Label, Listbox, Scale, Scrollbar, StringVar, Tk,
    BOTH, BOTTOM, FLAT, HORIZONTAL, LEFT, RIGHT, SUNKEN,
    X, Y, Button, TOP, END
)
from tkinter import filedialog

# ============================================================================
# SOUND GENERATOR
# ============================================================================

def generate_all_sounds(sounds_dir: str) -> None:
    """Create all required WAV files."""
    os.makedirs(sounds_dir, exist_ok=True)
    
    sound_specs = {
        "folder.wav": (250, 0.40, 0.7),
        "document.wav": (600, 0.35, 0.65),
        "pdf.wav": (1300, 0.25, 0.58),
        "audio.wav": (440, 0.40, 0.7),
        "video.wav": (1800, 0.18, 0.55),
        "image.wav": (1200, 0.28, 0.60),
        "boundary_top.wav": (900, 0.15, 0.75),
        "boundary_bottom.wav": (160, 0.15, 0.75),
        "test.wav": (440, 0.20, 0.5),
    }
    
    sample_rate = 44100
    
    for filename, (freq, dur, amp) in sound_specs.items():
        path = os.path.join(sounds_dir, filename)
        if not os.path.exists(path):
            try:
                n = int(sample_rate * dur)
                samples = []
                for i in range(n):
                    t = i / sample_rate
                    env = math.exp(-8.0 * t)
                    s = amp * env * math.sin(2 * math.pi * freq * t)
                    samples.append(int(s * 32767))
                
                stereo_data = b''
                for sample in samples:
                    stereo_data += struct.pack('<hh', sample, sample)
                
                with wave.open(path, 'w') as wf:
                    wf.setnchannels(2)
                    wf.setsampwidth(2)
                    wf.setframerate(sample_rate)
                    wf.writeframes(stereo_data)
            except Exception as e:
                print(f"[SoundGenerator] Error creating {filename}: {e}")


# ============================================================================
# NAVIGATION MANAGER
# ============================================================================

class NavigationManager:
    MOVED = "moved"
    BOUNDARY_TOP = "boundary_top"
    BOUNDARY_BOTTOM = "boundary_bottom"
    EMPTY = "empty"
    ENTER_FOLDER = "enter_folder"
    ENTER_AUDIO = "enter_audio"
    ENTER_OTHER = "enter_other"
    
    AUDIO_EXTENSIONS = frozenset({".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac"})
    
    def __init__(self) -> None:
        self._directory: Optional[str] = None
        self._entries: List[str] = []
        self._index: int = 0
    
    def load_directory(self, path: str) -> Tuple[bool, Optional[str]]:
        try:
            raw = os.listdir(path)
        except PermissionError:
            return False, "Permission denied"
        except FileNotFoundError:
            return False, "Folder not found"
        except NotADirectoryError:
            return False, "Path is not a directory"
        except OSError as exc:
            return False, str(exc)
        
        visible = [e for e in raw if not e.startswith(".")]
        dirs = sorted([e for e in visible if os.path.isdir(os.path.join(path, e))], key=str.casefold)
        files = sorted([e for e in visible if not os.path.isdir(os.path.join(path, e))], key=str.casefold)
        
        self._directory = path
        self._entries = dirs + files
        self._index = 0
        return True, None
    
    def move_down(self) -> str:
        if not self._entries:
            return self.EMPTY
        if self._index < len(self._entries) - 1:
            self._index += 1
            return self.MOVED
        return self.BOUNDARY_BOTTOM
    
    def move_up(self) -> str:
        if not self._entries:
            return self.EMPTY
        if self._index > 0:
            self._index -= 1
            return self.MOVED
        return self.BOUNDARY_TOP
    
    def move_home(self) -> str:
        if not self._entries:
            return self.EMPTY
        if self._index != 0:
            self._index = 0
            return self.MOVED
        return self.BOUNDARY_TOP
    
    def move_end(self) -> str:
        if not self._entries:
            return self.EMPTY
        if self._index != len(self._entries) - 1:
            self._index = len(self._entries) - 1
            return self.MOVED
        return self.BOUNDARY_BOTTOM
    
    def enter(self) -> Tuple[str, Optional[str]]:
        if not self._entries:
            return (self.EMPTY, None)
        path = self.current_path
        if path is None:
            return (self.EMPTY, None)
        if os.path.isdir(path):
            return (self.ENTER_FOLDER, path)
        ext = os.path.splitext(path)[1].lower()
        if ext in self.AUDIO_EXTENSIONS:
            return (self.ENTER_AUDIO, path)
        return (self.ENTER_OTHER, path)
    
    def parent_dir(self) -> Optional[str]:
        if self._directory is None:
            return None
        stripped = self._directory.rstrip(os.sep)
        parent = os.path.dirname(stripped)
        if not parent or os.path.normpath(parent) == os.path.normpath(self._directory):
            return None
        return parent
    
    @property
    def is_loaded(self) -> bool:
        return self._directory is not None
    
    @property
    def current_dir(self) -> Optional[str]:
        return self._directory
    
    @property
    def entries(self) -> List[str]:
        return list(self._entries)
    
    @property
    def index(self) -> int:
        return self._index
    
    @property
    def total(self) -> int:
        return len(self._entries)
    
    @property
    def current_entry(self) -> Optional[str]:
        return self._entries[self._index] if self._entries else None
    
    @property
    def current_path(self) -> Optional[str]:
        if not self._entries or self._directory is None:
            return None
        return os.path.join(self._directory, self._entries[self._index])


# ============================================================================
# SPATIAL AUDIO MANAGER
# ============================================================================

class SpatialAudioManager:
    _LEFT = (1.00, 0.20)
    _CENTRE = (0.75, 0.75)
    _RIGHT = (0.20, 1.00)
    
    def get_pan(self, index: int, total: int) -> Tuple[float, float]:
        if total <= 1:
            return self._CENTRE
        t = index / (total - 1)
        if t <= 0.5:
            u = t / 0.5
            L0, R0 = self._LEFT
            L1, R1 = self._CENTRE
        else:
            u = (t - 0.5) / 0.5
            L0, R0 = self._CENTRE
            L1, R1 = self._RIGHT
        left = round(L0 + u * (L1 - L0), 4)
        right = round(R0 + u * (R1 - R0), 4)
        return (left, right)


# ============================================================================
# TTS MANAGER - SIMPLIFIED
# ============================================================================

class TTSManager:
    def __init__(self, rate: int = 160) -> None:
        self._engine: Optional[pyttsx3.Engine] = None
        self._queue: queue.Queue = queue.Queue()
        self._running: bool = True
        self._rate: int = rate
        self._engine_ready = False
        self._current_text = ""
        self._is_speaking = False
        
        # Start the speech thread
        self._thread = threading.Thread(target=self._process_queue, daemon=True)
        self._thread.start()
        
        # Wait for engine to be ready
        for _ in range(30):
            if self._engine_ready:
                break
            time.sleep(0.1)
    
    def _init_engine(self) -> None:
        if self._engine is None:
            try:
                self._engine = pyttsx3.init()
                self._engine.setProperty('rate', self._rate)
                voices = self._engine.getProperty('voices')
                for voice in voices:
                    if 'female' in voice.name.lower() or 'zira' in voice.name.lower():
                        self._engine.setProperty('voice', voice.id)
                        break
                self._engine_ready = True
                print("[TTSManager] Engine initialized")
            except Exception as e:
                print(f"[TTSManager] Error: {e}")
                self._engine = None
    
    def speak(self, text: str) -> None:
        if not text:
            return
        print(f"[TTSManager] Queued: {text}")
        self._queue.put(text)
    
    def _process_queue(self) -> None:
        self._init_engine()
        while self._running:
            try:
                text = self._queue.get(timeout=0.1)
                if text and self._engine:
                    try:
                        self._is_speaking = True
                        self._current_text = text
                        self._engine.say(text)
                        self._engine.runAndWait()
                        self._is_speaking = False
                        print(f"[TTSManager] Spoke: {text}")
                    except Exception as e:
                        print(f"[TTSManager] Error: {e}")
                        self._is_speaking = False
                        self._engine = None
                        self._init_engine()
            except queue.Empty:
                continue
    
    def is_speaking(self) -> bool:
        return self._is_speaking
    
    def shutdown(self) -> None:
        self._running = False
        if self._engine:
            try:
                self._engine.stop()
            except:
                pass


# ============================================================================
# RESONANCE CUE MANAGER
# ============================================================================

class ResonanceCueManager:
    def __init__(self, sounds_dir: str) -> None:
        self._sounds_dir = sounds_dir
        self._sounds: dict[str, mixer.Sound] = {}
        self._channel: Optional[mixer.Channel] = None
        self._volume: float = 0.8
        
        self._load_all()
        self._reserve_channel()
    
    def _load_all(self) -> None:
        sound_files = [
            "folder.wav", "document.wav", "pdf.wav", 
            "audio.wav", "video.wav", "image.wav",
            "boundary_top.wav", "boundary_bottom.wav",
            "test.wav"
        ]
        
        for name in sound_files:
            path = os.path.join(self._sounds_dir, name)
            if os.path.isfile(path):
                try:
                    self._sounds[name] = mixer.Sound(path)
                    print(f"[ResonanceCueManager] Loaded: {name}")
                except Exception as exc:
                    print(f"[ResonanceCueManager] Cannot load {name}: {exc}")
    
    def _reserve_channel(self) -> None:
        try:
            if mixer.get_num_channels() < 4:
                mixer.set_num_channels(8)
            self._channel = mixer.Channel(1)
            if self._channel:
                self._channel.set_volume(self._volume, self._volume)
            print("[ResonanceCueManager] Channel reserved")
        except Exception as exc:
            print(f"[ResonanceCueManager] Channel setup error: {exc}")
    
    def _get_sound_for_path(self, path: str) -> str:
        if os.path.isdir(path):
            return "folder.wav"
        ext = os.path.splitext(path)[1].lower()
        
        ext_map = {
            ".doc": "document.wav", ".docx": "document.wav",
            ".txt": "document.wav", ".rtf": "document.wav",
            ".odt": "document.wav", ".csv": "document.wav",
            ".pdf": "pdf.wav",
            ".mp3": "audio.wav", ".wav": "audio.wav", ".ogg": "audio.wav",
            ".flac": "audio.wav", ".m4a": "audio.wav", ".aac": "audio.wav",
            ".mp4": "video.wav", ".mov": "video.wav", ".avi": "video.wav",
            ".mkv": "video.wav", ".wmv": "video.wav", ".webm": "video.wav",
            ".png": "image.wav", ".jpg": "image.wav", ".jpeg": "image.wav",
            ".gif": "image.wav", ".bmp": "image.wav", ".webp": "image.wav",
        }
        
        return ext_map.get(ext, "document.wav")
    
    def play_sound(self, sound_name: str, left: float = 0.75, right: float = 0.75) -> bool:
        sound = self._sounds.get(sound_name)
        if sound is None:
            sound = self._sounds.get("test.wav")
            if sound is None:
                print(f"[ResonanceCueManager] No sound: {sound_name}")
                return False
        
        if self._channel is None:
            print("[ResonanceCueManager] No channel")
            return False
        
        try:
            self._channel.play(sound)
            self._channel.set_volume(left * self._volume, right * self._volume)
            print(f"[ResonanceCueManager] Playing: {sound_name}")
            return True
        except Exception as e:
            print(f"[ResonanceCueManager] Play error: {e}")
            return False
    
    def play_for_path(self, path: str, left: float = 0.75, right: float = 0.75) -> bool:
        sound_name = self._get_sound_for_path(path)
        return self.play_sound(sound_name, left, right)
    
    def play_boundary(self, which: str) -> bool:
        return self.play_sound(f"boundary_{which}.wav")
    
    def play_test(self) -> bool:
        return self.play_sound("test.wav")
    
    def stop_all(self) -> None:
        if self._channel:
            self._channel.stop()
    
    def set_volume(self, volume: float) -> None:
        self._volume = max(0.0, min(1.0, volume))
        if self._channel:
            self._channel.set_volume(self._volume, self._volume)


# ============================================================================
# GUI MANAGER
# ============================================================================

_BG = "#000000"
_YELLOW = "#FFD700"
_WHITE = "#FFFFFF"
_DIM = "#666666"
_PANEL = "#111111"
_BORDER = "#333333"

_TYPE_FG = {
    "DIR": "#FFD700",
    "AUDIO": "#44FF88",
    "PDF": "#FF7755",
    "DOC": "#FFFFFF",
    "IMG": "#00CCFF",
    "VID": "#CC88FF",
    "FILE": "#888888",
}

_EXT_TAG = {
    ".doc": "DOC", ".docx": "DOC", ".txt": "DOC", ".rtf": "DOC",
    ".pdf": "PDF",
    ".mp3": "AUDIO", ".wav": "AUDIO", ".ogg": "AUDIO",
    ".mp4": "VID", ".mov": "VID", ".avi": "VID",
    ".png": "IMG", ".jpg": "IMG", ".jpeg": "IMG",
}

def _type_tag(path: str) -> str:
    if os.path.isdir(path):
        return "DIR"
    return _EXT_TAG.get(os.path.splitext(path)[1].lower(), "FILE")


class GUIManager:
    def __init__(self) -> None:
        # Initialize pygame mixer
        try:
            mixer.init(frequency=44100, size=-16, channels=2)
            print("[GUIManager] Pygame mixer initialized")
        except Exception as exc:
            print(f"[GUIManager] mixer.init failed: {exc}")
        
        # Sub-managers
        self.tts = TTSManager(rate=160)
        self.spatial = SpatialAudioManager()
        self.nav = NavigationManager()
        self.resonance: Optional[ResonanceCueManager] = None
        
        # State
        self._speech_job: Optional[str] = None
        self._current_item = ""
        
        # Root window
        self.root = Tk()
        self.root.title("PECuE Navigator - Accessible File Navigation System")
        self.root.geometry("650x650")
        self.root.configure(bg=_BG)
        self.root.resizable(True, True)
        self.root.focus_force()
        
        # Generate and load sounds
        self._init_sounds()
        
        # Build GUI
        self._build_widgets()
        self._bind_keys()
        
        # Speak welcome message after window is ready
        self.root.after(1000, self._speak_welcome)
    
    def _speak_welcome(self) -> None:
        """Speak the welcome message."""
        welcome = "Welcome to PECUE. This is an audio cue Navigator. Press Navigate to browse files and folders."
        self.tts.speak(welcome)
        print(f"[GUIManager] Welcome: {welcome}")
    
    def _init_sounds(self) -> None:
        sounds_dir = str(pathlib.Path(__file__).parent / "sounds")
        generate_all_sounds(sounds_dir)
        try:
            self.resonance = ResonanceCueManager(sounds_dir)
            print("[GUIManager] Sounds initialized")
        except Exception as exc:
            print(f"[GUIManager] ResonanceCueManager failed: {exc}")
    
    def _test_audio(self) -> None:
        if self.resonance:
            self.resonance.play_test()
    
    def _build_widgets(self) -> None:
        r = self.root
        
        # Title
        Label(r, text="PECuE Navigator",
              font=("Arial", 22, "bold"), bg=_BG, fg=_YELLOW,
              takefocus=0).pack(pady=(16, 2))
        Label(r, text="Accessible File Navigation System",
              font=("Arial", 12), bg=_BG, fg=_WHITE,
              takefocus=0).pack(pady=(0, 10))
        
        # Path display
        self._path_var = StringVar(value="No folder selected — press Navigate to begin")
        path_label = Label(r, textvariable=self._path_var,
                          font=("Arial", 9), bg=_PANEL, fg=_DIM,
                          relief=FLAT, wraplength=620, justify=LEFT,
                          takefocus=0)
        path_label.pack(fill=X, padx=10, pady=(0, 5))
        
        # File Navigator
        Label(r, text="File Navigator",
              font=("Arial", 11, "bold"), bg=_BG, fg=_YELLOW,
              anchor="w", takefocus=0).pack(fill=X, padx=10, pady=(6, 1))
        
        nav_outer = Frame(r, bg=_BORDER, bd=1, relief=SUNKEN)
        nav_outer.pack(fill=BOTH, expand=True, padx=10, pady=(0, 5))
        
        nav_sb = Scrollbar(nav_outer, orient="vertical", bg=_BORDER, troughcolor=_BG)
        nav_sb.pack(side=RIGHT, fill=Y)
        
        self._listbox = Listbox(
            nav_outer,
            yscrollcommand=nav_sb.set,
            bg=_BG, fg=_WHITE,
            selectbackground=_YELLOW, selectforeground=_BG,
            font=("Courier", 12),
            activestyle="dotbox",
            takefocus=1,
            width=62, height=14,
            exportselection=False,
        )
        self._listbox.pack(side=LEFT, fill=BOTH, expand=True)
        nav_sb.config(command=self._listbox.yview)
        
        # Keyboard hint
        hint = "↑ ↓ = navigate   Enter = open   Backspace = parent   Home/End = first/last   F1 = status"
        Label(r, text=hint, font=("Arial", 8), bg=_BG, fg=_DIM,
              anchor="w", takefocus=0).pack(fill=X, padx=10, pady=(2, 5))
        
        # Control buttons
        ctrl = Frame(r, bg=_BG)
        ctrl.pack(pady=10)
        
        nav_btn = Button(
            ctrl, text="Navigate", command=self._on_navigate,
            font=("Arial", 11, "bold"),
            bg=_BG, fg=_YELLOW,
            activebackground=_YELLOW, activeforeground=_BG,
            takefocus=1, padx=25, pady=8,
        )
        nav_btn.grid(row=0, column=0, padx=10)
        nav_btn.bind("<FocusIn>", lambda e: self.tts.speak("Navigate button"))
        
        stop_btn = Button(
            ctrl, text="Stop", command=self._stop_all,
            font=("Arial", 11, "bold"),
            bg=_BG, fg=_YELLOW,
            activebackground=_YELLOW, activeforeground=_BG,
            takefocus=1, padx=25, pady=8,
        )
        stop_btn.grid(row=0, column=1, padx=10)
        stop_btn.bind("<FocusIn>", lambda e: self.tts.speak("Stop button"))
        
        test_btn = Button(
            ctrl, text="Test Audio", command=self._test_audio,
            font=("Arial", 11, "bold"),
            bg=_BG, fg=_YELLOW,
            activebackground=_YELLOW, activeforeground=_BG,
            takefocus=1, padx=25, pady=8,
        )
        test_btn.grid(row=0, column=2, padx=10)
        test_btn.bind("<FocusIn>", lambda e: self.tts.speak("Test Audio button"))
        
        # Volume
        vol_frame = Frame(r, bg=_BG)
        vol_frame.pack(pady=(4, 10))
        
        Label(vol_frame, text="Volume", font=("Arial", 10), bg=_BG, fg=_WHITE,
              takefocus=0).pack(side=LEFT, padx=(0, 10))
        
        self._volume_scale = Scale(
            vol_frame, from_=0, to=100, orient=HORIZONTAL,
            command=self._on_volume_change,
            bg=_BG, fg=_YELLOW, troughcolor=_BORDER,
            length=380, highlightthickness=0, takefocus=1,
        )
        self._volume_scale.set(80)
        self._volume_scale.pack(side=LEFT)
        self._volume_scale.bind("<FocusIn>", lambda e: self.tts.speak("Volume control"))
        
        # Status bar
        self._status_var = StringVar(value="Ready")
        status_label = Label(r, textvariable=self._status_var,
                            relief=SUNKEN, anchor="w",
                            font=("Arial", 10),
                            bg="#1a1a1a", fg=_WHITE)
        status_label.pack(side=BOTTOM, fill=X)
    
    def _on_volume_change(self, value: str) -> None:
        try:
            vol = float(value) / 100.0
            if self.resonance:
                self.resonance.set_volume(vol)
        except Exception:
            pass
    
    def _bind_keys(self) -> None:
        lb = self._listbox
        lb.bind("<Up>", self._key_up)
        lb.bind("<Down>", self._key_down)
        lb.bind("<Return>", self._key_enter)
        lb.bind("<BackSpace>", self._key_backspace)
        lb.bind("<Home>", self._key_home)
        lb.bind("<End>", self._key_end)
        lb.bind("<FocusIn>", lambda e: self.tts.speak("File list"))
        self.root.bind("<F1>", self._announce_orientation)
        self.root.bind("<Escape>", lambda e: self._exit_app())
        
        # Mouse click support
        self._listbox.bind("<ButtonRelease-1>", self._on_click)
    
    def _on_click(self, event) -> None:
        selection = self._listbox.curselection()
        if selection:
            idx = selection[0]
            if idx != self.nav.index:
                self.nav._index = idx
                self._sync_selection()
                self._speak_item()
    
    def _key_up(self, _event) -> str:
        result = self.nav.move_up()
        self._handle_move(result)
        return "break"
    
    def _key_down(self, _event) -> str:
        result = self.nav.move_down()
        self._handle_move(result)
        return "break"
    
    def _key_home(self, _event) -> str:
        result = self.nav.move_home()
        self._handle_move(result)
        return "break"
    
    def _key_end(self, _event) -> str:
        result = self.nav.move_end()
        self._handle_move(result)
        return "break"
    
    def _handle_move(self, result: str) -> None:
        if result == NavigationManager.MOVED:
            self._sync_selection()
            self._speak_item()
            print(f"[GUIManager] Moved to: {self.nav.current_entry}")
        elif result == NavigationManager.BOUNDARY_TOP:
            if self.resonance:
                self.resonance.play_boundary("top")
            self.tts.speak("Top of list")
        elif result == NavigationManager.BOUNDARY_BOTTOM:
            if self.resonance:
                self.resonance.play_boundary("bottom")
            self.tts.speak("End of list")
    
    def _key_enter(self, _event) -> str:
        if not self.nav.is_loaded or self.nav.total == 0:
            self.tts.speak("No items")
            return "break"
        
        action, path = self.nav.enter()
        if path is None:
            self.tts.speak("Nothing to open")
            return "break"
        
        if action == NavigationManager.ENTER_FOLDER:
            self._load_dir(path)
            self.tts.speak(f"Opened folder {os.path.basename(path)}")
        else:
            # For files: speak name → sound → open
            self._speak_item()
            self.root.after(600, lambda p=path: self._open_file(p))
        
        return "break"
    
    def _key_backspace(self, _event) -> str:
        if not self.nav.is_loaded:
            return "break"
        parent = self.nav.parent_dir()
        if parent:
            self._load_dir(parent)
            self.tts.speak("Up one folder")
        else:
            self.tts.speak("Already at root")
        return "break"
    
    def _on_navigate(self) -> None:
        self.tts.speak("Select a folder")
        folder = filedialog.askdirectory(title="Select a folder")
        if not folder:
            self.tts.speak("Cancelled")
            return
        self._load_dir(folder)
        self._listbox.focus_set()
    
    def _load_dir(self, path: str) -> None:
        print(f"[GUIManager] Loading: {path}")
        ok, err = self.nav.load_directory(path)
        if not ok:
            self._set_status(f"Error: {err}")
            self.tts.speak(f"Error: {err}")
            return
        
        display_path = path if len(path) <= 72 else f"…{path[-70:]}"
        self._path_var.set(f"📂  {display_path}")
        folder_name = os.path.basename(path.rstrip(os.sep)) or path
        self._set_status(f"{self.nav.total} items – {folder_name}")
        
        self._listbox.delete(0, END)
        for entry in self.nav.entries:
            full = os.path.join(path, entry)
            tag = _type_tag(full)
            self._listbox.insert(END, f"[{tag:<5}]  {entry}")
            self._listbox.itemconfig(END, foreground=_TYPE_FG.get(tag, _WHITE))
        
        if self.nav.total > 0:
            self._sync_selection()
            self._speak_item()
            self.tts.speak(f"Loaded {self.nav.total} items")
        else:
            self.tts.speak("Folder is empty")
        self._listbox.focus_set()
    
    def _sync_selection(self) -> None:
        idx = self.nav.index
        self._listbox.selection_clear(0, END)
        self._listbox.selection_set(idx)
        self._listbox.activate(idx)
        self._listbox.see(idx)
    
    def _speak_item(self) -> None:
        """
        SPEAK THE NAME FIRST, THEN PLAY THE RESONANCE CUE.
        This is the correct order: Voice → Sound
        """
        path = self.nav.current_path
        name = self.nav.current_entry
        if path is None or name is None:
            return
        
        # Get the name without extension for cleaner speech
        name_without_ext = os.path.splitext(name)[0]
        
        # Get spatial position
        idx, total = self.nav.index, self.nav.total
        left, right = self.spatial.get_pan(idx, total)
        
        # Cancel any pending speech
        if self._speech_job is not None:
            self.root.after_cancel(self._speech_job)
            self._speech_job = None
        
        print(f"[GUIManager] Speaking: {name_without_ext}")
        
        # STEP 1: Speak the name FIRST (voice)
        self.tts.speak(name_without_ext)
        print(f"Saying {name_without_ext}")
        
        # STEP 2: Play the resonance cue AFTER speaking (sound)
        # Use a longer delay to ensure the speech finishes
        if self.resonance:
            self._speech_job = self.root.after(
                500,  # Wait 500ms for speech to complete
                lambda p=path, l=left, r=right: self.resonance.play_for_path(p, l, r)
            )
            print(f"[GUIManager] Scheduled sound for: {name}")
    
    def _open_file(self, path: str) -> None:
        try:
            if not os.path.exists(path):
                self.tts.speak("File not found")
                return
            
            if sys.platform.startswith("win"):
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
            
            filename = os.path.basename(path)
            self.tts.speak(f"Opening {filename}")
            self._set_status(f"Opening: {filename}")
            print(f"[GUIManager] Opened: {filename}")
        except Exception as e:
            self.tts.speak("Cannot open file")
            self._set_status(f"Error: {str(e)}")
            print(f"[GUIManager] Error: {e}")
    
    def _stop_all(self) -> None:
        if self.resonance:
            self.resonance.stop_all()
        self._set_status("Stopped")
        self.tts.speak("Stopped")
    
    def _exit_app(self) -> None:
        self.tts.speak("Goodbye")
        self.root.after(500, self.root.quit)
    
    def _announce_orientation(self, _event=None) -> None:
        if not self.nav.is_loaded:
            self.tts.speak("No folder loaded. Press Navigate.")
            return
        folder = os.path.basename((self.nav.current_dir or "").rstrip(os.sep)) or "root"
        if self.nav.total == 0:
            msg = f"Folder {folder} is empty"
        else:
            current = self.nav.current_entry or "nothing"
            pos = self.nav.index + 1
            total = self.nav.total
            msg = f"Folder {folder}. Item {pos} of {total}. Current: {current}"
        self.tts.speak(msg)
        print(f"[GUIManager] Orientation: {msg}")
    
    def _set_status(self, text: str) -> None:
        self._status_var.set(text)
        self.root.update_idletasks()
    
    def run(self) -> None:
        self.root.mainloop()
        self.tts.shutdown()


# ============================================================================
# MAIN
# ============================================================================

def main() -> None:
    app = GUIManager()
    app.run()

if __name__ == "__main__":
    main()