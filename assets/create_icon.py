from pathlib import Path

from PIL import Image, ImageDraw


size = 1024
image = Image.new("RGBA", (size, size))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((24, 24, 1000, 1000), radius=224, fill="#1e303d")
draw.rounded_rectangle((134, 310, 274, 358), radius=24, fill="#edf5f5")
draw.rounded_rectangle((134, 666, 274, 714), radius=24, fill="#edf5f5")
draw.polygon([(316, 200), (316, 824), (810, 512)], fill="#74e2bd")
image.save(
    Path(__file__).with_name("app.ico"),
    format="ICO",
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
