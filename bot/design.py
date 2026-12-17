"""قفل التصميم.

التصميم بيتقرأ من design/spec.json. البصمة في design/spec.sha256 هي القفل:
لو الملف اتغيّر ولو بحرف، كل حاجة بتفشل بدل ما ترندر بتصميم تاني.

مفيش أي دالة هنا بتاخد قيمة تصميم من رسالة شات.
"""
import hashlib
import json
import os
import shutil

LOCKED_MESSAGE = "التصميم مقفول: spec.json مش مطابق للبصمة المعتمدة"


class DesignLockError(Exception):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_lock(path):
    with open(path, encoding="utf-8") as f:
        raw = f.read().strip()
    return raw.split()[0].lower() if raw else ""


class Design:
    def __init__(self, spec_path, lock_path):
        self.spec_path = os.path.abspath(spec_path)
        self.lock_path = os.path.abspath(lock_path)
        self.expected = read_lock(self.lock_path)
        if not self.expected:
            raise DesignLockError("ملف البصمة فاضي: " + self.lock_path)
        self.actual = sha256_file(self.spec_path)
        if self.actual != self.expected:
            raise DesignLockError(
                "%s\nالمتوقع %s لكن الموجود %s" % (LOCKED_MESSAGE, self.expected, self.actual))
        with open(self.spec_path, encoding="utf-8") as f:
            self.spec = json.load(f)
        for key in ("canvas", "band", "caption", "audio", "output", "name"):
            if key not in self.spec:
                raise DesignLockError("spec.json ناقص قسم: " + key)

    # ---------------- وصول للقيم (قراءة بس)
    @property
    def fingerprint(self):
        return self.actual

    @property
    def canvas(self):
        return self.spec["canvas"]

    @property
    def band(self):
        return self.spec["band"]

    @property
    def caption(self):
        return self.spec["caption"]

    @property
    def audio(self):
        return self.spec["audio"]

    @property
    def output(self):
        return self.spec["output"]

    @property
    def name(self):
        return self.spec["name"]

    # ---------------- قيم مشتقة
    def band_y_for(self, source_height):
        """أول صف في الباند بالنسبة لارتفاع المصدر — من spec بس."""
        ratio = float(self.band.get("source_y_ratio", 0.29))
        return int(round(int(source_height) * ratio))

    def montage_args(self, source, captions, out, band_y=None, pipeline_dir=None):
        """أرغيومنتس montage.py. مفيش أي قيمة بتيجي من بره spec إلا المسارات."""
        if band_y is None:
            band_y = self.band_y_for(probe_height(source))
        return [
            "--source", os.path.abspath(source),
            "--captions", os.path.abspath(captions),
            "--out", os.path.abspath(out),
            "--band-y", str(int(band_y)),
        ]

    def expected_output(self):
        return {
            "width": int(self.canvas["width"]),
            "height": int(self.canvas["height"]),
            "fps": int(self.canvas["fps"]),
            "video_codec": "h264",
            "audio_codec": "aac",
        }


def probe_height(path):
    import subprocess
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=height", "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True).stdout.strip()
    try:
        return int(out.splitlines()[0])
    except (IndexError, ValueError):
        raise DesignLockError("مش قادر أقرأ أبعاد المصدر: " + str(path))


def enforce_pipeline_spec(design, pipeline_dir):
    """يخلّي النسخة اللي السكريبت بيقراها هي التصميم المقفول بالظبط.

    montage.py/render.py بيقروا spec.json من جوه فولدر البايبلاين. لو حد عدّل
    النسخة دي، بنرجّعها من design/spec.json (المقفول بالبصمة) — مش بنرندر بحاجة تانية.
    """
    target = os.path.join(pipeline_dir, "spec.json")
    if not os.path.exists(target):
        raise DesignLockError("مفيش spec.json في البايبلاين: " + target)
    if sha256_file(target) == design.fingerprint:
        return False
    with open(design.spec_path, "rb") as src, open(target, "wb") as dst:
        shutil.copyfileobj(src, dst)
    if sha256_file(target) != design.fingerprint:
        raise DesignLockError("فشل إعادة كتابة spec.json في البايبلاين")
    return True


def load(root):
    spec = os.path.join(root, "design", "spec.json")
    lock = os.path.join(root, "design", "spec.sha256")
    return Design(spec, lock)
