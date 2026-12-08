# 从渲染出的 mp4 抽几帧拼成一张检查图：python grab.py <mp4> <out.jpg> t1 t2 ...
import sys, av
from PIL import Image
path, out, ts = sys.argv[1], sys.argv[2], [float(x) for x in sys.argv[3:]]
c = av.open(path); st = c.streams.video[0]
dur = float(st.duration * st.time_base); frames = {}
want = sorted(ts); i = 0
for f in c.decode(st):
    t = float(f.pts * st.time_base)
    while i < len(want) and t >= want[i]:
        frames[want[i]] = f.to_image(); i += 1
    if i >= len(want): break
print('duration', round(dur, 2), 'size', st.width, st.height, 'got', len(frames))
ims = [frames[t] for t in want if t in frames]
w = 960; ims = [im.resize((w, int(im.height * w / im.width))) for im in ims]
cols = 2; rows = (len(ims) + 1) // 2
sheet = Image.new('RGB', (cols * w, rows * ims[0].height))
for k, im in enumerate(ims): sheet.paste(im, ((k % cols) * w, (k // cols) * im.height))
sheet.save(out, quality=85)
