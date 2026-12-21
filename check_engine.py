import os
from pathlib import Path
from io import BytesIO
from tempfile import TemporaryDirectory
import numpy as np
from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
with TemporaryDirectory() as folder:
    os.environ["NEGPY_USER_DIR"] = folder + "/state"
    from PyQt6.QtWidgets import QApplication

    app = QApplication([])
    from safelight_engine import prepare, render

    paths = []
    for i in range(3):
        p = Path(folder) / f"frame{i}.tif"
        x = np.linspace(0.08, 0.89, 720)
        a = np.broadcast_to(x, (480, 720))
        rgb = np.stack([a, a * 0.73, a * 0.54], axis=2)
        Image.fromarray((rgb * (218 + i * 12)).astype("uint8")).save(p)
        paths.append(p)
    for bw in (False, True):
        f = prepare(paths, bw, True)
        assert len(f) == 3
        b = render(f[0], edge=512)
        c = render(f[0], [35, 0, 0, 0, 0], edge=512)
        d = render(f[0], edge=0)
        im = np.asarray(Image.open(BytesIO(b)))
        edited = np.asarray(Image.open(BytesIO(c)))
        if not bw:
            warm = np.asarray(Image.open(BytesIO(render(f[0], [0, 0, 50, 0, 0], 512))))
            pink = np.asarray(Image.open(BytesIO(render(f[0], [0, 0, 0, 50, 0], 512))))
            assert warm[:, :, 2].mean() < im[:, :, 2].mean()
            assert pink[:, :, 1].mean() < im[:, :, 1].mean()
        print("BW" if bw else "C41", im.shape, im[:, 60].mean(), im[:, -60].mean(), im.mean(), edited.mean(), Image.open(BytesIO(d)).size)
        assert im[:, 60].mean() > im[:, -60].mean() and edited.mean() < im.mean()
    assert len(list(Path(folder).glob("frame*"))) == 3
