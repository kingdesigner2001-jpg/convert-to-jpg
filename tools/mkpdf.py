import sys
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, Table, TableStyle, KeepTogether
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
D="/usr/share/fonts/truetype/dejavu/"
pdfmetrics.registerFont(TTFont("V", D+"DejaVuSans.ttf")); pdfmetrics.registerFont(TTFont("VB", D+"DejaVuSans-Bold.ttf"))
from reportlab.lib.fonts import addMapping
addMapping("V",0,0,"V"); addMapping("V",1,0,"VB"); addMapping("V",0,1,"V"); addMapping("V",1,1,"VB")
VER=sys.argv[2]
ACC=colors.HexColor("#9C7C45"); INK=colors.HexColor("#1C1917"); MUT=colors.HexColor("#6B635C")
H1=ParagraphStyle("h1",fontName="VB",fontSize=22,leading=27,textColor=INK,spaceAfter=2)
SUB=ParagraphStyle("sub",fontName="V",fontSize=10.5,leading=15,textColor=MUT,spaceAfter=10)
H2=ParagraphStyle("h2",fontName="VB",fontSize=13.5,leading=18,textColor=ACC,spaceBefore=12,spaceAfter=5)
P=ParagraphStyle("p",fontName="V",fontSize=10.5,leading=15.5,textColor=INK,spaceAfter=4)
LI=ParagraphStyle("li",parent=P,leftIndent=14,bulletIndent=2,spaceAfter=3)
NOTE=ParagraphStyle("n",parent=P,fontSize=9.5,leading=13.5,textColor=MUT)
def li(t): return Paragraph(t, LI, bulletText="•")
def num(n,t): return Paragraph(t, LI, bulletText=f"{n}.")
s=[]
s.append(Paragraph("XPRESS Convert", H1))
s.append(Paragraph(f"Hướng dẫn sử dụng · bản {VER} · công cụ ảnh của XPRESS DESIGN: ảnh ra JPG 4K, PDF ra PNG nét trắng hoặc tách ảnh", SUB))

s.append(Paragraph("1. Bắt đầu", H2))
s.append(num(1,"Giải nén file zip vào một thư mục cố định, ví dụ <b>D:\\Tools\\XPRESS Convert</b>. App là một file duy nhất <b>XpressConvert.exe</b>, không cần cài đặt."))
s.append(num(2,"Bấm đúp <b>XpressConvert.exe</b>. Lần đầu mở, Windows có thể báo <i>“Windows protected your PC”</i> vì app chưa có chữ ký số: bấm <b>More info</b> rồi <b>Run anyway</b>."))
s.append(num(3,"Mỗi lần mở app mất vài giây để khởi động. Muốn mở nhanh, chuột phải vào exe, chọn <b>Pin to taskbar</b> hoặc <b>Send to › Desktop</b>."))

s.append(Paragraph("2. Cách dùng nhanh", H2))
s.append(num(1,"Kéo ảnh, PDF hoặc cả thư mục vào khung (hoặc bấm vào khung để chọn). File vào <b>danh sách chờ</b>, chưa đổi ngay."))
s.append(num(2,"Chọn Cỡ ảnh ra, Chất lượng, cách làm với PDF và các tùy chọn."))
s.append(num(3,"Bấm nút <b>Chuyển đổi</b> ở góc dưới bên phải (hoặc Ctrl+Enter). Thả thêm file lúc nào cũng được, file mới vào danh sách chờ cho lần bấm sau."))
s.append(Paragraph("3. Màn hình chính", H2))
s.append(Image("/home/user/guide/gui_annot.png", width=170*mm, height=170*mm*1336/1680))
s.append(Spacer(1,4))
rows=[["1","Khung kéo thả","Kéo ảnh, PDF hoặc cả thư mục từ thư mục máy tính thả vào đây, hoặc bấm vào khung để chọn. File vào danh sách chờ."],
["2","Cỡ ảnh ra","4K (cạnh dài 3840 px, mặc định), 5K (5120), 8K (7680) hoặc Giữ nguyên. Ảnh nhỏ hơn cỡ đã chọn được phóng lên, ảnh lớn hơn giữ nguyên cỡ."],
["3","Chất lượng","Độ nén JPG. 90 là mặc định, đẹp và nhẹ. 95–100 cho ảnh in hoặc gửi khách."],
["4","File PDF","Nét trắng PNG: bản vẽ ra PNG nét trắng nền trong suốt. Tách ảnh: lấy ra các ảnh có sẵn trong PDF. Tách trang PDF: mỗi trang một file PDF. Trang ra JPG: mỗi trang một ảnh JPG."],
["5","Tùy chọn","AI thêm chi tiết: phóng ảnh bằng AI để ảnh nhỏ bớt mờ. Quét thư mục con: đổi cả ảnh trong các thư mục bên trong. Mở thư mục khi xong: tự mở thư mục JPG."],
["6","Tiến trình","Ảnh đang đổi, số ảnh đã xong và thời gian còn lại."],
["7","Danh sách ảnh","File chờ hiện chữ Chờ. Sau khi đổi: cỡ trước → sau, cách phóng, thời gian, Xong. Chọn dòng rồi bấm Delete để bỏ khỏi danh sách; bấm đúp dòng đã xong để mở thư mục."],
["8","Nút dưới cùng","Xóa danh sách · Dừng (Esc) · Mở thư mục kết quả · <b>Chuyển đổi (số file chờ)</b>."],
["9","Hướng dẫn, Cập nhật","Hướng dẫn mở tóm tắt này ngay trong app (phím F1). Cập nhật: kiểm tra và cài bản mới."]]
t=Table([[Paragraph(f"<b>{a}</b>",P),Paragraph(f"<b>{b}</b>",P),Paragraph(c,P)] for a,b,c in rows],colWidths=[9*mm,32*mm,129*mm])
t.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("LINEBELOW",(0,0),(-1,-2),0.4,colors.HexColor("#E2DCD4")),("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),4)]))
s.append(t)

s.append(Paragraph("4. Ảnh được lưu ở đâu", H2))
s.append(li("Ảnh JPG lưu vào thư mục con <b>JPG</b> nằm ngay trong thư mục chứa ảnh gốc. Ảnh gốc không bị sửa hay xóa."))
s.append(li("Kéo cả thư mục vào thì thư mục <b>JPG</b> được tạo trong thư mục đó. Bật Quét thư mục con thì cấu trúc thư mục con được giữ nguyên bên trong <b>JPG</b>."))
s.append(li("Thả lại ảnh đã đổi thì app đổi lại. Nếu trong <b>JPG</b> đã có ảnh trùng tên, ảnh mới được thêm đuôi <b>_1</b>, <b>_2</b>… để không ghi đè."))
s.append(li("Nền trong suốt (PNG) được đổi thành nền trắng. Ảnh chụp điện thoại được xoay đúng chiều theo thông tin trong ảnh."))
s.append(li("Đọc được: PNG, JPG, JPEG, WebP, BMP, TIFF, GIF, HEIC/HEIF (ảnh iPhone), AVIF. Ảnh JPG có sẵn chỉ được đổi lại khi cần phóng lên."))

s.append(Paragraph("5. Phóng 4K bằng AI", H2))
s.append(li("App dùng mô hình Real-ESRGAN để vẽ thêm chi tiết khi phóng ảnh nhỏ, thay vì chỉ kéo to rồi làm nét."))
s.append(li("Máy có card đồ họa: app tự dùng card nếu nhanh hơn CPU, góc dưới trái hiện <b>AI: chạy trên card đồ họa</b>. Không có thì chạy bằng CPU, chậm hơn."))
s.append(li("Thời gian tham khảo trên máy 2 nhân, không card: ảnh 684×488 khoảng 7–15 giây, ảnh 1200×900 khoảng 20–50 giây. Máy làm việc thường nhanh hơn nhiều."))
s.append(li("Ảnh đã lớn hơn cỡ đã chọn thì không phóng. Muốn đổi nhanh mà không phóng AI, tắt <b>AI thêm chi tiết</b> hoặc chọn <b>Giữ nguyên</b>."))

s.append(Paragraph("6. File PDF: 4 cách làm", H2))
s.append(li("Kéo file PDF vào khung như kéo ảnh, có thể kéo cùng lúc với ảnh. Chọn cách làm ở dòng <b>File PDF</b> trước khi kéo."))
s.append(li("<b>Tách ảnh</b>: lấy ra các ảnh có sẵn trong PDF (render, moodboard, ảnh sản phẩm) giữ chất lượng gốc. Ảnh JPG giữ nguyên file gốc, ảnh nền trong suốt lưu PNG. Ảnh lặp ở nhiều trang chỉ lưu một lần, ảnh nhỏ dưới 64 px (biểu tượng) bị bỏ qua. Ảnh lưu vào thư mục con <b>ANH PDF</b> cạnh file PDF, tên <b>&lt;tên file&gt; T03-1.jpg</b> (trang 3, ảnh thứ 1)."))
s.append(li("<b>Trang ra JPG</b>: mỗi trang thành một ảnh JPG nền trắng. Cạnh dài theo <b>Cỡ ảnh ra</b> (4K mặc định; Giữ nguyên là 300 dpi), độ nén theo <b>Chất lượng</b>. Lưu vào thư mục con <b>TRANG JPG</b>, tên <b>&lt;tên file&gt; - trang 01.jpg</b>."))
s.append(li("<b>Tách trang PDF</b>: mỗi trang thành một file PDF riêng, giữ nguyên nét và chữ. Lưu vào thư mục con <b>TRANG PDF</b>, tên <b>&lt;tên file&gt; - trang 01.pdf</b>."))
s.append(li("<b>Nét trắng PNG</b> (mặc định), dành cho mặt bằng, bản vẽ:"))
s.append(li("Mỗi trang thành một ảnh PNG: nét và chữ chuyển sang màu trắng, nền trong suốt, cắt sát bản vẽ, 300 dpi. Dùng ngay làm mặt bằng trên nền tối trong Canva."))
s.append(li("Kết quả lưu vào thư mục con <b>PNG</b> cạnh file PDF, tên <b>layout_white &lt;tên file&gt; T1.png</b>, <b>T2.png</b>… theo trang."))
s.append(li("Khung tên và viền giấy có trong PDF vẫn được giữ. Cần thì cắt thêm trong Photoshop hoặc Canva."))
s.append(Image("/home/user/test/pdf_prev.png", width=120*mm, height=120*mm*828/1192))
s.append(Paragraph("Ví dụ: mặt bằng sau khi đổi, đặt trên nền tối để thấy nét trắng.", NOTE))

s.append(Paragraph("7. Cập nhật bản mới", H2))
s.append(li("Mỗi lần mở, app tự kiểm tra bản mới. Khi có, nút góc trên phải đổi thành <b>Cập nhật lên x.x</b>: bấm là app tự tải, thay file và mở lại."))
s.append(li("Nút tự tải file, tự thay bản cũ và tự mở lại, không cần mở trình duyệt hay giải nén."))
s.append(li("Giải nén app vào một thư mục cố định rồi mở từ đó. Mở exe ngay trong file zip thì bản cập nhật không được giữ."))
s.append(li("Cài đặt (cỡ ảnh, chất lượng, các công tắc) được nhớ cho lần mở sau."))

s.append(Paragraph("8. Phím tắt", H2))
s.append(li("<b>Ctrl+O</b>: chọn ảnh hoặc PDF · <b>Ctrl+Shift+O</b>: chọn cả thư mục · <b>Ctrl+Enter</b>: chuyển đổi · <b>Delete</b>: bỏ dòng đang chọn · <b>Esc</b>: dừng · <b>F1</b>: hướng dẫn"))

s.append(Paragraph("9. Khi gặp lỗi", H2))
for a,b in [("Không kéo ảnh vào được","Kéo từ thư mục máy tính (File Explorer). Ảnh trên trình duyệt hay Zalo cần lưu ra máy trước rồi mới kéo. Hoặc bấm vào khung để chọn ảnh."),
            ("Windows chặn không cho mở","Bấm More info › Run anyway. Nếu phần mềm diệt virus xóa file, thêm thư mục chứa app vào danh sách cho phép."),
            ("AI chậm","Tắt AI thêm chi tiết, hoặc để app chạy trong lúc làm việc khác. Có thể bấm Dừng bất cứ lúc nào, ảnh đã xong vẫn giữ."),
            ("Ảnh báo Lỗi trong danh sách","File hỏng hoặc định dạng chưa hỗ trợ. Mở thử bằng phần mềm xem ảnh khác. PDF có mật khẩu chưa đổi được."),
            ("Góc dưới trái báo AI lỗi","App tự quay về cách phóng thường. Nhắn Claude kèm ảnh chụp màn hình để sửa.")]:
    s.append(KeepTogether([Paragraph(f"<b>{a}</b>",P), Paragraph(b, NOTE)]))
s.append(Spacer(1,10))
s.append(Paragraph(f"XPRESS Convert {VER} · XPRESS DESIGN · Mô hình AI Real-ESRGAN (BSD 3-Clause, Xintao Wang). Chi tiết giấy phép trong THIRD_PARTY.txt.", NOTE))
def foot(c,d):
    c.saveState(); c.setFont("V",8); c.setFillColor(MUT); c.drawRightString(A4[0]-18*mm,10*mm,f"Trang {d.page}"); c.restoreState()
SimpleDocTemplate(sys.argv[1],pagesize=A4,leftMargin=20*mm,rightMargin=20*mm,topMargin=18*mm,bottomMargin=16*mm,
                  title="XPRESS Convert - Hướng dẫn sử dụng",author="XPRESS DESIGN").build(s,onFirstPage=foot,onLaterPages=foot)
print("ok")
