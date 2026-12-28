import sys
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
pdfmetrics.registerFont(TTFont("V","/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
W,H=landscape(A3); c=canvas.Canvas(sys.argv[1],pagesize=(W,H))
for floor in (1,2):
    c.setLineWidth(0.5); c.rect(10*mm,10*mm,W-20*mm,H-20*mm)
    ox,oy=60*mm,50*mm
    c.setLineWidth(4); c.rect(ox,oy,260*mm,180*mm)
    c.setLineWidth(2.5); c.line(ox+120*mm,oy,ox+120*mm,oy+180*mm); c.line(ox+120*mm,oy+90*mm,ox+260*mm,oy+90*mm)
    c.setLineWidth(0.6)
    for k in range(0,120,6): c.line(ox+k*mm,oy+10*mm,ox+(k+6)*mm,oy+16*mm)  # hatch
    c.arc(ox+120*mm-18*mm,oy+30*mm-18*mm,ox+120*mm+18*mm,oy+30*mm+18*mm,0,90)
    c.setStrokeColorRGB(0.85,0.1,0.1); c.setLineWidth(0.8); c.line(ox,oy-12*mm,ox+260*mm,oy-12*mm); c.setStrokeColorRGB(0,0,0)
    c.setFillGray(0.55); c.rect(ox+150*mm,oy+110*mm,60*mm,40*mm,fill=1,stroke=0); c.setFillGray(0)
    c.setFont("V",14); c.drawString(ox+30*mm,oy+120*mm,"PHÒNG KHÁCH"); c.drawString(ox+160*mm,oy+40*mm,"BẾP" if floor==1 else "PN1"); c.drawString(ox+170*mm,oy+160*mm,"WC")
    c.setFont("V",9); c.drawString(ox+100*mm,oy-18*mm,"12000")
    c.rect(W-120*mm,10*mm,110*mm,35*mm); c.setFont("V",10); c.drawString(W-115*mm,35*mm,f"MẶT BẰNG BỐ TRÍ NỘI THẤT TẦNG {floor}")
    c.showPage()
c.save(); print("ok")
