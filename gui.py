import tkinter as tk
from tkinter import filedialog, messagebox
import os
import threading
from pydub import AudioSegment
import sounddevice as sd
import numpy as np
import torch
from demucs.pretrained import get_model
from demucs.apply import apply_model
import torchaudio
import soundfile as sf

class SpleeterGUI:
    def __init__(self, root):
        self.playback_ended = False
        self.root = root
        self.root.title("Demucs Track Separator")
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

        # Separate button
        self.sep_btn = tk.Button(root, text="Separate Tracks", command=self.separate)
        self.sep_btn.pack(pady=10)

        # Frame for stem controls
        self.stem_frame = tk.Frame(root)
        self.stem_frame.pack(pady=10)
        # Loading label (hidden by default)
        self.loading_label = tk.Label(root, text="Separating... Please wait", font=("Arial", 12, "italic"), fg="blue")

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
        self.root.after(0, lambda: self.loading_label.pack(pady=10))
        try:
            input_path = os.path.abspath(self.audio_path)
            output_dir = os.path.abspath("output")
            os.makedirs(output_dir, exist_ok=True)
            device = 'cuda' if torch.cuda.is_available() else 'cpu'
            model = get_model('htdemucs')
            model.to(device)
            wav, sr = torchaudio.load(input_path)
            # Ensure stereo input for Demucs
            if wav.shape[0] == 1:
                wav = wav.repeat(2, 1)
            with torch.no_grad():
                sources = apply_model(model, wav[None], device=device, split=True)
            # Get stem names from model
            self.stem_names = model.sources
            stems = {name: sources[0, i].cpu().numpy() for i, name in enumerate(self.stem_names)}
            self.stem_volumes = {name: 1.0 for name in self.stem_names}
            self.clear_stem_widgets()
            base = os.path.splitext(os.path.basename(self.audio_path))[0]
            output_subdir = os.path.join(output_dir, base)
            os.makedirs(output_subdir, exist_ok=True)
            for name in self.stem_names:
                path = os.path.join(output_subdir, f"{name}.wav")
                sf.write(path, stems[name].T, sr)
                self.add_stem_controls(name, path)
            self.root.after(0, self.setup_playback_controls)
            self.root.after(0, lambda: messagebox.showinfo("Done", "Separation complete!"))
        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror("Error", str(e)))
        finally:
            self.root.after(0, self.loading_label.pack_forget)

    def setup_playback_controls(self):
        self.playback_frame = tk.Frame(self.root)
        self.playback_frame.pack(pady=10)
        self.play_btn = tk.Button(self.playback_frame, text="Play", command=self.toggle_playback)
        self.play_btn.pack(side="left", padx=5)
        self.timeline = tk.Scale(self.playback_frame, from_=0, to=100, orient="horizontal", length=400, label="Timeline", command=self.scrub)
        self.timeline.pack(side="left", padx=5)
        self.is_playing = False
        self.stream = None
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
        self.playback_ended = False
        # Stop any existing playback
        self.stop_playback()
        if not self.master_audio:
            return
        self.is_playing = True
        self.play_btn.config(text="Pause")
        # Always use the full master_audio for playback
        segment = self.master_audio
        array = segment.get_array_of_samples()
        samples = np.array(array).astype(np.float32)
        if segment.channels == 2:
            samples = samples.reshape((-1, 2))
        else:
            samples = samples.reshape((-1, 1))
        samples /= (2 ** (8 * segment.sample_width - 1))
        # Set frame index based on current_position (ms)
        self._playback_frame_idx = int((self.current_position / 1000) * segment.frame_rate)
        total_frames = samples.shape[0]
        def callback(outdata, frames, time, status):
            start = self._playback_frame_idx
            end = start + frames
            chunk = samples[start:end]
            if len(chunk) < frames:
                outdata[:len(chunk)] = chunk
                outdata[len(chunk):] = 0
                self._playback_frame_idx += len(chunk)
                if not self.playback_ended:
                    self.playback_ended = True
                    self.root.after(0, self.stop_playback)
            else:
                outdata[:] = chunk
                self._playback_frame_idx += frames
            # Update timeline position
            self.current_position = int((self._playback_frame_idx / segment.frame_rate) * 1000)
        try:
            self.stream = sd.OutputStream(
                samplerate=segment.frame_rate,
                channels=segment.channels,
                dtype='float32',
                callback=callback
            )
            self.stream.start()
        except Exception as e:
            self.is_playing = False
            self.play_btn.config(text="Play")
            messagebox.showerror("Playback Error", f"Could not play audio: {e}")
            return
        self.root.after(100, self.update_timeline)

    def stop_playback(self):
        self.playback_ended = True
        self.is_playing = False
        self.play_btn.config(text="Play")
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def update_timeline(self):
        if self.duration_ms == 0 or not self.is_playing or self.playback_ended:
            if not self.playback_ended:
                self.stop_playback()
            return
        self.current_position += 100
        if self.current_position >= self.duration_ms:
            self.current_position = self.duration_ms
            self.timeline.set(100)
            self.stop_playback()
            return
        self.timeline.set(int(self.current_position / self.duration_ms * 100))
        if self.is_playing and self.stream is not None:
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
            if name not in self.stem_widgets:
                continue  # Skip if widget not ready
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
        slider = tk.Scale(frame, from_=0, to=2, resolution=0.01, orient="horizontal", label="Volume")
        slider.set(1.0)
        slider.pack(side="left", padx=5)
        # Only apply volume when user releases the slider
        def on_slider_release(event, n=stem_name, s=slider):
            self.set_volume(n, float(s.get()))
        slider.bind('<ButtonRelease-1>', on_slider_release)
        mute_var = tk.BooleanVar(value=False)
        mute_btn = tk.Checkbutton(frame, text="Mute", variable=mute_var, command=lambda n=stem_name, v=mute_var: self.set_mute(n, v))
        mute_btn.pack(side="left", padx=5)
        export_btn = tk.Button(frame, text="Export", command=lambda n=stem_name, p=stem_path: self.export_stem(n, p))
        export_btn.pack(side="left", padx=5)
        self.stem_widgets[stem_name] = {"slider": slider, "export_btn": export_btn, "path": stem_path, "mute_var": mute_var}
        self.mute_states[stem_name] = False

    def export_stem(self, stem_name, stem_path):
        # Prompt user to select export location
        export_path = filedialog.asksaveasfilename(
            defaultextension='.wav',
            filetypes=[('WAV files', '*.wav')],
            initialfile=f'{stem_name}.wav',
            title=f'Export {stem_name.capitalize()} Stem'
        )
        if export_path:
            try:
                with open(stem_path, 'rb') as src, open(export_path, 'wb') as dst:
                    dst.write(src.read())
                messagebox.showinfo('Export', f'{stem_name.capitalize()} exported successfully!')
            except Exception as e:
                messagebox.showerror('Export Error', str(e))

    def set_mute(self, stem_name, mute_var):
        self.mute_states[stem_name] = mute_var.get()
        self.mix_stems()
        if self.is_playing:
            self.stop_playback()
            self.root.after(100, self.start_playback)

    def set_volume(self, stem_name, value):
        self.stem_volumes[stem_name] = value
        self.mix_stems()
        # Optionally, preview mixed audio here

if __name__ == "__main__":
    root = tk.Tk()
    app = SpleeterGUI(root)
    root.mainloop()