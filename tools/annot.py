from PIL import Image, ImageDraw, ImageFont
im=Image.open("/home/user/guide/gui_windows.png").convert("RGB").crop((0,0,840,668))
im=im.resize((im.width*2,im.height*2),Image.LANCZOS); d=ImageDraw.Draw(im)
f=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",26)
pts=[(1,560,300),(2,30,624),(3,30,692),(4,30,764),(5,30,840),(6,30,996),(7,920,1306),(8,1380,30)]
for n,x,y in pts:
    r=22; d.ellipse((x-r,y-r,x+r,y+r),fill=(231,76,60),outline="white",width=3); d.text((x,y),str(n),fill="white",font=f,anchor="mm")
im.save("/home/user/guide/gui_annot.png"); print(im.size)
