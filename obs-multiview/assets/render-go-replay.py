from PIL import Image, ImageDraw, ImageFont
import numpy as np
from pathlib import Path
import subprocess, math
W,H,FPS,N=1920,1080,60,72
import argparse
parser=argparse.ArgumentParser(description='Render silent alpha-channel GO REPLAY stinger (requires Pillow, NumPy, FFmpeg).')
parser.add_argument('--output',type=Path,default=Path(__file__).with_name('GO-Replay-1080p60.webm'))
parser.add_argument('--font',default='/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-BoldOblique.ttf')
parser.add_argument('--midpoint',type=Path,help='Optional single preview PNG')
args=parser.parse_args()
out=args.output
FONT=args.font
# Wipe design in the same palette and geometry as the approved preview.
layerW=round(2.4*W); offset=round(.7*W)
x=np.arange(layerW,dtype=np.float32)[None,:]-offset
y=np.arange(H,dtype=np.float32)[:,None]
skew=(y-H/2)*math.tan(math.radians(19))
u=(x+skew)/W
v=y/H
layer=np.zeros((H,layerW,4),dtype=np.uint8)
def fill(a,b,left,right):
 mask=(u>=a)&(u<=b)
 f=np.clip((u-a)/(b-a),0,1)
 for c in range(3):
  col=np.clip(left[c]*(1-f)+right[c]*f+5*(.5-v),0,255).astype(np.uint8)
  layer[:,:,c][mask]=col[mask]
 layer[:,:,3][mask]=255
fill(-.37,1.37,(26,13,26),(19,8,19))
fill(-.21,1.25,(151,17,50),(58,9,30))
fill(-.07,1.07,(31,19,32),(51,11,30))
fill(-.21,-.195,(255,90,117),(176,35,67))
fill(1.235,1.25,(214,46,74),(103,10,40))
fill(.08,.088,(235,64,96),(164,23,54))
fill(.13,.133,(255,210,220),(219,87,111))
fill(.83,.846,(120,32,57),(76,18,40))
# Subtle diagonal gleam within the central band.
m=(u>.62)&(u<.70)
for c,target in enumerate((255,172,177)):
   alpha=.13*(1-np.abs((u-.66)/.04))
   chan=layer[:,:,c]; chan[m]=(chan[m]*(1-alpha[m])+target*alpha[m]).astype(np.uint8)
wipe=Image.fromarray(layer,'RGBA')
# Render the logo as a separate graphic, no company name.
font=ImageFont.truetype(FONT,205)
logo=Image.new('RGBA',(1590,325),(0,0,0,0));d=ImageDraw.Draw(logo)
x0=15
for i,clr in enumerate([(157,39,69,255),(223,54,86,255),(255,237,239,255)]):
 x=x0+i*88; d.polygon([(x,48),(x+84,150),(x,252),(x+28,150)],fill=clr)
tx=321; baseline=224
d.text((tx,baseline),'GO',font=font,fill='#ff4668',anchor='ls',stroke_width=0)
length=round(d.textlength('GO',font=font))
d.text((tx+length+22,baseline),'REPLAY',font=font,fill='#fff6f5',anchor='ls')
# Crop to actual logo bounds before adding accent underline.
bounds=logo.getbbox(); logo=logo.crop((0,0,bounds[2]+3,bounds[3]+3))
d=ImageDraw.Draw(logo)
# underline in a separate canvas for precise proportions
under=Image.new('RGBA',(logo.width,logo.height+32),(0,0,0,0));under.alpha_composite(logo)
d=ImageDraw.Draw(under);d.rectangle((tx,logo.height+7,under.width-4,logo.height+19),fill='#ff4a6b')
d.rectangle((tx+int((under.width-tx)*.48),logo.height+7,under.width-4,logo.height+19),fill='#fff5f5')
logo=under
def ease(t):
 t=min(1,max(0,t));return t*t*(3-2*t)
cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgba','-s',f'{W}x{H}','-r',str(FPS),'-i','-','-an','-c:v','libvpx-vp9','-pix_fmt','yuva420p','-b:v','0','-crf','19','-deadline','good','-cpu-used','4','-row-mt','1','-auto-alt-ref','0',str(out)]
proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
for i in range(N):
 ms=i*1000/FPS
 # First and last frame intentionally entirely transparent.
 if i==0 or i==N-1: frame=Image.new('RGBA',(W,H),(0,0,0,0))
 else:
  xpos=1.6*(1-ease(ms/480)) if ms<=480 else (0 if ms<720 else -1.6*ease((ms-720)/480))
  frame=Image.new('RGBA',(W,H),(0,0,0,0))
  frame.alpha_composite(wipe,(round(xpos*W)-offset,0))
  enter=ease((ms-270)/200);leave=1-ease((ms-750)/200)
  opacity=enter*leave
  if opacity>0:
   scale=.84+enter*.16+(1-leave)*.12
   im=logo.resize((round(logo.width*scale),round(logo.height*scale)),Image.Resampling.LANCZOS)
   if opacity<.999: im.putalpha(im.getchannel('A').point(lambda a: round(a*opacity)))
   frame.alpha_composite(im,(round((W-im.width)/2+((1-enter)*.1-(1-leave)*.1)*W),round((H-im.height)/2)))
 if i==36:
  assert frame.getchannel('A').getextrema()==(255,255),'The cut must be masked'
  if args.midpoint: frame.save(args.midpoint)
 proc.stdin.write(frame.tobytes())
proc.stdin.close()
if proc.wait():raise SystemExit('ffmpeg failed')
print(out, out.stat().st_size)
