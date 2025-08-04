import tkinter as tk
from tkinter import filedialog, messagebox
import os
import soundfile as sf
import threading
from pydub import AudioSegment
import simpleaudio as sa
import numpy as np
import subprocess

class SpleeterGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Spleeter Track Separator")
        self.audio_path = None
        self.stems = {}
        self.stem_volumes = {}
        self.separator = None
        self.stem_names = []
        self.stem_widgets = {}
        self.mute_states = {}

        # File selection
        self.file_btn = tk.Button(root, text="Select Audio File", command=self.select_file)
        self.file_btn.pack(pady=5)
        self.file_label = tk.Label(root, text="No file selected")
        self.file_label.pack(pady=5)

        # Stem selection
        self.stem_var = tk.StringVar(value="2stems")
        self.stem_menu = tk.OptionMenu(root, self.stem_var, "2stems", "4stems", "5stems")
        self.stem_menu.pack(pady=5)

        # Separate button
        self.sep_btn = tk.Button(root, text="Separate Tracks", command=self.separate)
        self.sep_btn.pack(pady=10)

        # Frame for stem controls
        self.stem_frame = tk.Frame(root)
        self.stem_frame.pack(pady=10)

    def select_file(self):
        path = filedialog.askopenfilename(filetypes=[("Audio Files", "*.mp3 *.wav *.flac")])
        if path:
            self.audio_path = path
            self.file_label.config(text=os.path.basename(path))

    def clear_stem_widgets(self):
        for widget in self.stem_frame.winfo_children():
            widget.destroy()
        self.stem_widgets = {}

    def separate(self):
        if not self.audio_path:
            messagebox.showerror("Error", "Please select an audio file.")
            return
        threading.Thread(target=self.run_separation, daemon=True).start()

    def run_separation(self):
        stem_mode = self.stem_var.get()
        # Use Docker for Spleeter separation with GPU support
        input_path = os.path.abspath(self.audio_path)
        output_dir = os.path.abspath("output")
        audio_dir = os.path.dirname(input_path)
        # Use built-in models in the Docker image, specify preset with -p spleeter:<preset>
        cmd = [
            'docker', 'run', '--rm', '--gpus', 'all',
            '-v', f'{audio_dir}:/audio',
            '-v', f'{output_dir}:/output',
            'deezer/spleeter:3.6-5stems',
            'separate', '-i', f'/audio/{os.path.basename(input_path)}',
            '-o', '/output',
            '-p', f'spleeter:{stem_mode}'
        ]
        try:
            result = subprocess.run(cmd, check=True, capture_output=True, text=True)
            print(result.stdout)
            print(result.stderr)
        except subprocess.CalledProcessError as e:
            error_msg = e.stderr or e.stdout or str(e)
            print(error_msg)
            self.root.after(0, lambda: messagebox.showerror("Docker Error", error_msg))
            return
        base = os.path.splitext(os.path.basename(self.audio_path))[0]
        output_subdir = os.path.join("output", base)
        self.stem_names = []
        if stem_mode == "2stems":
            self.stem_names = ["vocals", "accompaniment"]
        elif stem_mode == "4stems":
            self.stem_names = ["vocals", "drums", "bass", "other"]
        elif stem_mode == "5stems":
            self.stem_names = ["vocals", "drums", "bass", "piano", "other"]
        self.stem_volumes = {name: 1.0 for name in self.stem_names}
        self.clear_stem_widgets()
        for name in self.stem_names:
            self.add_stem_controls(name, os.path.join(output_subdir, f"{name}.wav"))
        self.root.after(0, self.setup_playback_controls)
        self.root.after(0, lambda: messagebox.showinfo("Done", "Separation complete!"))

    def setup_playback_controls(self):
        self.playback_frame = tk.Frame(self.root)
        self.playback_frame.pack(pady=10)
        self.play_btn = tk.Button(self.playback_frame, text="Play", command=self.toggle_playback)
        self.play_btn.pack(side="left", padx=5)
        self.timeline = tk.Scale(self.playback_frame, from_=0, to=100, orient="horizontal", length=400, label="Timeline", command=self.scrub)
        self.timeline.pack(side="left", padx=5)
        self.is_playing = False
        self.play_obj = None
        self.current_position = 0
        self.master_audio = None
        self.duration_ms = 0

    def toggle_playback(self):
        if not self.master_audio:
            self.mix_stems()
        if self.is_playing:
            self.stop_playback()
        else:
            self.start_playback()

    def start_playback(self):
        self.is_playing = True
        self.play_btn.config(text="Pause")
        segment = self.master_audio[self.current_position:]
        self.play_obj = sa.play_buffer(segment.raw_data, num_channels=segment.channels, bytes_per_sample=segment.sample_width, sample_rate=segment.frame_rate)
        self.root.after(100, self.update_timeline)

    def stop_playback(self):
        self.is_playing = False
        self.play_btn.config(text="Play")
        if self.play_obj:
            self.play_obj.stop()

    def update_timeline(self):
        if self.is_playing and self.play_obj.is_playing():
            self.current_position += 100
            self.timeline.set(int(self.current_position / self.duration_ms * 100))
            self.root.after(100, self.update_timeline)
        else:
            self.stop_playback()

    def scrub(self, value):
        self.current_position = int(float(value) / 100 * self.duration_ms)
        if self.is_playing:
            self.stop_playback()
            self.root.after(100, self.start_playback)  # Add a short delay before starting playback again

    def mix_stems(self):
        # Load and mix stems according to mute/volume
        segments = []
        self.duration_ms = 0
        for name in self.stem_names:
            if self.mute_states.get(name, False):
                continue
            volume = self.stem_volumes[name]
            seg = AudioSegment.from_wav(self.stem_widgets[name]["path"])
            if volume > 0:
                seg = seg.apply_gain(20 * np.log10(volume))
            else:
                seg = seg.apply_gain(-120)  # Effectively mute
            segments.append(seg)
            self.duration_ms = max(self.duration_ms, len(seg))
        if segments:
            self.master_audio = segments[0]
            for seg in segments[1:]:
                self.master_audio = self.master_audio.overlay(seg)
        else:
            self.master_audio = None

    def add_stem_controls(self, stem_name, stem_path):
        frame = tk.Frame(self.stem_frame)
        frame.pack(fill="x", pady=2)
        label = tk.Label(frame, text=stem_name.capitalize())
        label.pack(side="left")
        slider = tk.Scale(frame, from_=0, to=2, resolution=0.01, orient="horizontal", label="Volume", command=lambda v, n=stem_name: self.set_volume(n, float(v)))
        slider.set(1.0)
        slider.pack(side="left", padx=5)
        mute_var = tk.BooleanVar(value=False)
        mute_btn = tk.Checkbutton(frame, text="Mute", variable=mute_var, command=lambda n=stem_name, v=mute_var: self.set_mute(n, v))
        mute_btn.pack(side="left", padx=5)
        export_btn = tk.Button(frame, text="Export", command=lambda n=stem_name, p=stem_path: self.export_stem(n, p))
        export_btn.pack(side="left", padx=5)
        self.stem_widgets[stem_name] = {"slider": slider, "export_btn": export_btn, "path": stem_path, "mute_var": mute_var}
        self.mute_states[stem_name] = False

    def set_mute(self, stem_name, mute_var):
        self.mute_states[stem_name] = mute_var.get()
        self.mix_stems()

    def set_volume(self, stem_name, value):
        self.stem_volumes[stem_name] = value
        self.mix_stems()
        # Optionally, preview mixed audio here

if __name__ == "__main__":
    root = tk.Tk()
    app = SpleeterGUI(root)
    root.mainloop()