from pathlib import Path

from PIL import Image, ImageDraw


size = 1024
image = Image.new("RGBA", (size, size))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((24, 24, 1000, 1000), radius=220, fill="#172338")
draw.polygon([(222, 215), (354, 215), (802, 809), (670, 809)], fill="white")
draw.polygon([(665, 215), (798, 215), (354, 809), (222, 809)], fill="white")
draw.ellipse((635, 625, 945, 935), fill="#1557c0", outline="#f4f6f9", width=22)
draw.polygon([(756, 697), (756, 862), (855, 780)], fill="white")
image.save(
    Path(__file__).with_name("app.ico"),
    format="ICO",
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
