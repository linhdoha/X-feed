from pathlib import Path

from PIL import Image, ImageDraw


size = 1024
scale = size / 64
image = Image.new("RGBA", (size, size))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((2 * scale, 2 * scale, 62 * scale, 62 * scale), radius=16 * scale, fill="#183a38")


def stroke(points, color, width):
    points = [(x * scale, y * scale) for x, y in points]
    width *= scale
    draw.line(points, fill=color, width=int(width), joint="curve")
    for x, y in (points[0], points[-1]):
        draw.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=color)


stroke([(15, 17), (26, 45), (38, 17)], "#80e9c8", 6)
stroke([(40, 16), (49, 16), (49, 25)], "#e8fff7", 4)
stroke([(49, 16), (35, 30)], "#e8fff7", 4)
image.save(
    Path(__file__).with_name("app.ico"),
    format="ICO",
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
