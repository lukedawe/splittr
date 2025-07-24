import tkinter as tk
from tkinter import filedialog, messagebox
from spleeter.separator import Separator
import os
import soundfile as sf
import threading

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
        self.separator = Separator(f"spleeter:{stem_mode}")
        self.stems = self.separator.separate_to_file(self.audio_path, "output", audio_adapter=None, offset=0.0, duration=600.0, filename_format="{filename}/{instrument}.{codec}", codec="wav")
        base = os.path.splitext(os.path.basename(self.audio_path))[0]
        output_dir = os.path.join("output", base)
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
            self.add_stem_controls(name, os.path.join(output_dir, f"{name}.wav"))
        self.root.after(0, lambda: messagebox.showinfo("Done", "Separation complete!"))

    def add_stem_controls(self, stem_name, stem_path):
        frame = tk.Frame(self.stem_frame)
        frame.pack(fill="x", pady=2)
        label = tk.Label(frame, text=stem_name.capitalize())
        label.pack(side="left")
        slider = tk.Scale(frame, from_=0, to=2, resolution=0.01, orient="horizontal", label="Volume", command=lambda v, n=stem_name: self.set_volume(n, float(v)))
        slider.set(1.0)
        slider.pack(side="left", padx=5)
        export_btn = tk.Button(frame, text="Export", command=lambda n=stem_name, p=stem_path: self.export_stem(n, p))
        export_btn.pack(side="left", padx=5)
        self.stem_widgets[stem_name] = {"slider": slider, "export_btn": export_btn, "path": stem_path}

    def set_volume(self, stem_name, value):
        self.stem_volumes[stem_name] = value
        # Optionally, preview mixed audio here

    def export_stem(self, stem_name, stem_path):
        # Load audio, apply volume, and export
        data, rate = sf.read(stem_path)
        data = data * self.stem_volumes[stem_name]
        export_path = filedialog.asksaveasfilename(defaultextension=".wav", initialfile=f"{stem_name}.wav")
        if export_path:
            sf.write(export_path, data, rate)
            messagebox.showinfo("Exported", f"{stem_name} exported to {export_path}")

if __name__ == "__main__":
    root = tk.Tk()
    app = SpleeterGUI(root)
    root.mainloop()