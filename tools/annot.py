from PIL import Image, ImageDraw, ImageFont
im=Image.open("/home/user/guide/gui_windows.png").convert("RGB").crop((0,0,840,668))
im=im.resize((im.width*2,im.height*2),Image.LANCZOS); d=ImageDraw.Draw(im)
f=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",26)
pts=[(1,560,300),(2,30,624),(3,30,692),(4,30,762),(5,30,830),(6,30,946),(7,30,1064),(8,1500,1262),(9,1170,40)]
for n,x,y in pts:
    r=22; d.ellipse((x-r,y-r,x+r,y+r),fill=(231,76,60),outline="white",width=3); d.text((x,y),str(n),fill="white",font=f,anchor="mm")
im.save("/home/user/guide/gui_annot.png"); print(im.size)
