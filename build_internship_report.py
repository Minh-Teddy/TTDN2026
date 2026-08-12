from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_SECTION_START
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.enum.style import WD_STYLE_TYPE

OUT = r"D:\AIChatbot-Minh-Tele\BAO_CAO_THUC_TAP_CHATBOT_DA_KENH.docx"

def set_font(run, size=14, bold=False, italic=False):
    run.font.name = "Times New Roman"; run.font.size = Pt(size); run.bold = bold; run.italic = italic
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Times New Roman")

def shade(cell, fill):
    tcPr = cell._tc.get_or_add_tcPr(); shd = OxmlElement('w:shd'); shd.set(qn('w:fill'), fill); tcPr.append(shd)

def field(paragraph, code):
    run = paragraph.add_run(); fldChar = OxmlElement('w:fldChar'); fldChar.set(qn('w:fldCharType'), 'begin'); run._r.append(fldChar)
    run = paragraph.add_run(); instr = OxmlElement('w:instrText'); instr.set(qn('xml:space'), 'preserve'); instr.text = code; run._r.append(instr)
    run = paragraph.add_run(); fldChar = OxmlElement('w:fldChar'); fldChar.set(qn('w:fldCharType'), 'end'); run._r.append(fldChar)

def page_num(section, roman=False):
    p = section.header.paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.CENTER; field(p, 'PAGE')
    pg = OxmlElement('w:pgNumType'); pg.set(qn('w:fmt'), 'lowerRoman' if roman else 'decimal'); pg.set(qn('w:start'), '1'); section._sectPr.append(pg)

def para(doc, text, bold_lead=None, align=WD_ALIGN_PARAGRAPH.JUSTIFY, after=6):
    p=doc.add_paragraph(); p.alignment=align; p.paragraph_format.first_line_indent=Cm(1.27); p.paragraph_format.space_after=Pt(after); p.paragraph_format.line_spacing=1.5
    if bold_lead and text.startswith(bold_lead):
        a,b=text.split(':',1); set_font(p.add_run(a+':'),14,True); set_font(p.add_run(b),14)
    else: set_font(p.add_run(text),14)
    return p

def bullet(doc, text):
    p=doc.add_paragraph(style='List Bullet'); p.paragraph_format.left_indent=Cm(.75); p.paragraph_format.first_line_indent=Cm(-.35); p.paragraph_format.line_spacing=1.5; p.paragraph_format.space_after=Pt(3); set_font(p.add_run(text),14); return p

def heading(doc, text, level=1):
    p=doc.add_paragraph(text, style=f'Heading {level}'); p.alignment=WD_ALIGN_PARAGRAPH.CENTER if level==1 else WD_ALIGN_PARAGRAPH.LEFT; return p

def title_page(doc):
    for line,size,bold,space in [
        ('[TÊN TRƯỜNG ĐẠI HỌC]',16,True,0),('[TÊN KHOA/VIỆN]',16,True,28),
        ('BÁO CÁO THỰC TẬP TẠI DOANH NGHIỆP',20,True,20),
        ('PHÂN TÍCH, THIẾT KẾ VÀ XÂY DỰNG HỆ THỐNG CHATBOT ĐA KÊNH HỖ TRỢ DOANH NGHIỆP',18,True,42),
        ('Sinh viên thực hiện: [HỌ VÀ TÊN]',14,False,4),('Mã sinh viên: [MÃ SINH VIÊN]',14,False,4),
        ('Lớp: [LỚP]  |  Khóa: [KHÓA]',14,False,4),('Giảng viên hướng dẫn: [HỌ TÊN GVHD]',14,False,4),
        ('Đơn vị thực tập: [TÊN DOANH NGHIỆP]',14,False,4),('Người hướng dẫn tại doanh nghiệp: [HỌ VÀ TÊN]',14,False,72),
        ('[ĐỊA DANH], tháng [..] năm 2026',14,True,0)]:
        p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.paragraph_format.space_after=Pt(space); set_font(p.add_run(line),size,bold)

def new_page(doc): doc.add_page_break()

def simple_page(doc, title, paragraphs, bullets=None, level=2):
    heading(doc,title,level)
    for x in paragraphs: para(doc,x)
    for x in bullets or []: bullet(doc,x)

doc=Document(); sec=doc.sections[0]; sec.page_height=Cm(29.7); sec.page_width=Cm(21); sec.top_margin=Cm(2.5); sec.bottom_margin=Cm(2); sec.left_margin=Cm(3.5); sec.right_margin=Cm(2)
styles=doc.styles
normal=styles['Normal']; normal.font.name='Times New Roman'; normal.font.size=Pt(14); normal._element.rPr.rFonts.set(qn('w:eastAsia'),'Times New Roman')
for name,size in [('Heading 1',16),('Heading 2',15),('Heading 3',14)]:
    s=styles[name]; s.font.name='Times New Roman'; s.font.size=Pt(size); s.font.bold=True; s.font.color.rgb=RGBColor(0,0,0); s._element.rPr.rFonts.set(qn('w:eastAsia'),'Times New Roman'); s.paragraph_format.space_before=Pt(10); s.paragraph_format.space_after=Pt(8); s.paragraph_format.keep_with_next=True

title_page(doc); new_page(doc); title_page(doc)
new_page(doc); heading(doc,'GIẤY XÁC NHẬN CỦA ĐƠN VỊ THỰC TẬP',1); para(doc,'Sinh viên: [HỌ VÀ TÊN] đã thực tập tại [TÊN DOANH NGHIỆP] từ ngày [..../..../2026] đến ngày [..../..../2026]. Trong thời gian thực tập, sinh viên đã chấp hành nội quy, tham gia các công việc được giao và hoàn thành báo cáo theo kế hoạch.',align=WD_ALIGN_PARAGRAPH.JUSTIFY); para(doc,'Xác nhận của đơn vị thực tập\n(Ký, ghi rõ họ tên và đóng dấu)',align=WD_ALIGN_PARAGRAPH.RIGHT)
new_page(doc); heading(doc,'NHẬN XÉT CỦA ĐƠN VỊ THỰC TẬP',1); para(doc,'1. Ý thức tổ chức kỷ luật: ........................................................................................................\n\n2. Thái độ và tinh thần làm việc: .................................................................................................\n\n3. Kiến thức, kỹ năng chuyên môn: ..............................................................................................\n\n4. Kết quả công việc: ....................................................................................................................\n\n5. Đánh giá chung: ........................................................................................................................'); para(doc,'Người hướng dẫn tại doanh nghiệp\n(Ký và ghi rõ họ tên)',align=WD_ALIGN_PARAGRAPH.RIGHT)

front=doc.add_section(WD_SECTION_START.NEW_PAGE); front.top_margin=Cm(2.5); front.bottom_margin=Cm(2); front.left_margin=Cm(3.5); front.right_margin=Cm(2); page_num(front,True)
heading(doc,'LỜI CẢM ƠN',1); para(doc,'Em xin chân thành cảm ơn Ban Giám hiệu, quý thầy cô [TÊN KHOA/VIỆN] và đặc biệt là giảng viên hướng dẫn [HỌ TÊN GVHD] đã trang bị kiến thức, góp ý và định hướng trong suốt quá trình thực tập. Em trân trọng cảm ơn Ban lãnh đạo cùng các anh chị tại [TÊN DOANH NGHIỆP] đã tạo điều kiện tiếp cận môi trường làm việc thực tế, hỗ trợ tìm hiểu nghiệp vụ và hoàn thành các nhiệm vụ của đề tài.'); para(doc,'Do giới hạn về thời gian và kinh nghiệm, báo cáo khó tránh khỏi thiếu sót. Em kính mong nhận được ý kiến góp ý để tiếp tục hoàn thiện kiến thức và sản phẩm. Em xin chân thành cảm ơn.',align=WD_ALIGN_PARAGRAPH.JUSTIFY)
new_page(doc); heading(doc,'MỤC LỤC',1); p=doc.add_paragraph(); field(p,'TOC \\o "1-3" \\h \\z \\u'); para(doc,'Lưu ý: Mở file bằng Microsoft Word, chọn toàn bộ (Ctrl+A) và nhấn F9 để cập nhật mục lục, số trang, danh mục bảng và hình.',align=WD_ALIGN_PARAGRAPH.LEFT)
new_page(doc); heading(doc,'DANH MỤC CÁC THUẬT NGỮ, KÝ HIỆU VÀ CHỮ VIẾT TẮT',1)
abbr=[('AI','Artificial Intelligence - Trí tuệ nhân tạo'),('API','Application Programming Interface - Giao diện lập trình ứng dụng'),('CSDL','Cơ sở dữ liệu'),('JWT','JSON Web Token'),('KB','Knowledge Base - Kho tri thức'),('LLM','Large Language Model - Mô hình ngôn ngữ lớn'),('OAuth','Chuẩn ủy quyền truy cập'),('RAG','Retrieval-Augmented Generation - Sinh câu trả lời có tăng cường truy xuất'),('REST','Representational State Transfer'),('SaaS','Software as a Service - Phần mềm dạng dịch vụ'),('SPA','Single-Page Application'),('UI/UX','Giao diện/Trải nghiệm người dùng')]
t=doc.add_table(rows=1,cols=2); t.alignment=WD_TABLE_ALIGNMENT.CENTER; t.style='Table Grid'; t.columns[0].width=Cm(4); t.columns[1].width=Cm(11.5)
for i,x in enumerate(['Viết tắt','Giải thích']): t.cell(0,i).text=x; shade(t.cell(0,i),'D9EAF7')
for a,b in abbr: c=t.add_row().cells; c[0].text=a; c[1].text=b
for row in t.rows:
    for c in row.cells:
        c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
        for p in c.paragraphs:
            for r in p.runs: set_font(r,13)
new_page(doc); heading(doc,'DANH MỤC HÌNH VẼ',1); para(doc,'Hình 1.1. Mô hình hoạt động tổng quát của chatbot đa kênh ........................................ [cập nhật]\nHình 2.1. Kiến trúc tổng thể hệ thống ........................................................................... [cập nhật]\nHình 2.2. Luồng xử lý tin nhắn ...................................................................................... [cập nhật]\nHình 2.3. Mô hình dữ liệu khái quát .............................................................................. [cập nhật]',align=WD_ALIGN_PARAGRAPH.LEFT)
new_page(doc); heading(doc,'DANH MỤC BẢNG BIỂU',1); para(doc,'Bảng 1.1. So sánh chatbot theo kịch bản và chatbot dùng LLM ................................... [cập nhật]\nBảng 2.1. Công nghệ sử dụng ........................................................................................ [cập nhật]\nBảng 2.2. Các nhóm yêu cầu chức năng ........................................................................ [cập nhật]\nBảng 3.1. Kế hoạch kiểm thử ......................................................................................... [cập nhật]\nBảng 3.2. Kết quả kiểm thử ........................................................................................... [cập nhật]',align=WD_ALIGN_PARAGRAPH.LEFT)

body=doc.add_section(WD_SECTION_START.NEW_PAGE); body.top_margin=Cm(2.5); body.bottom_margin=Cm(2); body.left_margin=Cm(3.5); body.right_margin=Cm(2); page_num(body,False)
heading(doc,'MỞ ĐẦU',1)
simple_page(doc,'1. Lý do chọn đề tài',['Nhu cầu tư vấn khách hàng trên nhiều kênh tăng nhanh trong khi doanh nghiệp vừa và nhỏ thường thiếu nhân lực trực tuyến liên tục. Chatbot ứng dụng mô hình ngôn ngữ lớn và RAG có khả năng trả lời linh hoạt dựa trên dữ liệu riêng, giảm thời gian phản hồi và chuẩn hóa chất lượng phục vụ. Đề tài được lựa chọn nhằm vận dụng kiến thức phát triển phần mềm vào một bài toán có giá trị thực tiễn.'],level=2)
simple_page(doc,'2. Mục tiêu nghiên cứu',['Đề tài tập trung khảo sát, phân tích, thiết kế và xây dựng nguyên mẫu nền tảng chatbot đa kênh theo mô hình nhiều khách hàng.'],['Khảo sát công nghệ chatbot, LLM, RAG, webhook và kiến trúc ứng dụng web.','Phân tích yêu cầu của chủ doanh nghiệp, quản trị viên và khách hàng cuối.','Thiết kế kiến trúc, dữ liệu, API và các cơ chế bảo mật cần thiết.','Xây dựng các chức năng quản lý bot, kho tri thức, kết nối kênh và theo dõi sử dụng.','Lập kế hoạch, thực hiện kiểm thử và đánh giá kết quả.'],2)
simple_page(doc,'3. Đối tượng và phạm vi nghiên cứu',['Đối tượng nghiên cứu gồm mô hình chatbot hỗ trợ doanh nghiệp, kỹ thuật RAG, FastAPI, React, PostgreSQL, webhook, OAuth và phương pháp triển khai bằng Docker. Phạm vi thực hiện là nguyên mẫu phần mềm trong thời gian thực tập tại [TÊN DOANH NGHIỆP], ưu tiên luồng Facebook Messenger và duy trì khả năng tích hợp Telegram, Zalo. Đề tài không đi sâu huấn luyện mô hình nền hoặc xây dựng cổng thanh toán hoàn chỉnh.'],level=2)
simple_page(doc,'4. Kết quả mong muốn và cấu trúc báo cáo',['Kết quả mong muốn là một hệ thống có thể tạo và quản lý chatbot, nạp tri thức riêng, trả lời tin nhắn, quản lý người dùng và theo dõi hạn mức. Báo cáo gồm ba chương: Chương 1 trình bày cơ sở lý thuyết và khảo sát; Chương 2 phân tích, thiết kế hệ thống; Chương 3 mô tả cài đặt, kiểm thử và kết quả đạt được.'],level=2)

pages=[
('CHƯƠNG 1. CƠ SỞ LÝ THUYẾT VÀ KHẢO SÁT','1.1. Tổng quan chatbot',['Chatbot là chương trình mô phỏng hội thoại giữa người và hệ thống qua văn bản hoặc giọng nói. Trong doanh nghiệp, chatbot thường đảm nhận tư vấn sản phẩm, trả lời câu hỏi thường gặp, hướng dẫn quy trình và thu thập thông tin khách hàng. Một chatbot hiệu quả cần hiểu ý định, duy trì ngữ cảnh, truy xuất dữ liệu đúng và chuyển tiếp cho nhân viên khi vượt phạm vi.','Giải pháp theo kịch bản có ưu điểm dễ kiểm soát nhưng khó bao phủ cách diễn đạt tự nhiên. Chatbot dùng LLM linh hoạt hơn, song cần ràng buộc dữ liệu và chính sách để hạn chế câu trả lời thiếu căn cứ.']),
('','1.2. Mô hình ngôn ngữ lớn và kỹ thuật RAG',['Mô hình ngôn ngữ lớn tạo văn bản dựa trên xác suất của chuỗi token. Khả năng sinh ngôn ngữ giúp chatbot giao tiếp tự nhiên nhưng kiến thức của mô hình có thể không cập nhật hoặc không phản ánh dữ liệu riêng của doanh nghiệp.','RAG khắc phục hạn chế trên bằng cách tách tài liệu thành các đoạn, biểu diễn thành vector, truy xuất đoạn liên quan với câu hỏi rồi đưa ngữ cảnh đó vào mô hình sinh. Chất lượng hệ thống phụ thuộc vào dữ liệu nguồn, chiến lược chia đoạn, mô hình embedding, truy vấn và prompt.']),
('','1.3. Webhook, REST API và OAuth',['Webhook là cơ chế nền tảng bên ngoài chủ động gửi sự kiện đến URL do hệ thống cung cấp. Với ứng dụng nhắn tin, webhook phải xác thực chữ ký, phản hồi nhanh và xử lý lặp an toàn. REST API được dùng giữa giao diện quản trị và backend, còn OAuth cho phép chủ shop cấp quyền truy cập Fanpage mà không cung cấp mật khẩu.','Các token truy cập được xem là dữ liệu nhạy cảm. Chúng cần được mã hóa khi lưu, không xuất hiện trong log hoặc phản hồi cho trình duyệt, đồng thời phải có cơ chế thu hồi và làm mới phù hợp.']),
('','1.4. Công nghệ phát triển',['Backend sử dụng Python và FastAPI để xây dựng API bất đồng bộ; SQLAlchemy quản lý truy cập dữ liệu; Alembic kiểm soát phiên bản lược đồ. Frontend sử dụng React, TypeScript và Vite. PostgreSQL phù hợp với dữ liệu quan hệ, giao dịch và trường JSONB cấu hình linh hoạt. Docker hỗ trợ đóng gói môi trường nhất quán.','Việc tách tiến trình webhook và quản trị làm giảm ảnh hưởng chéo: lưu lượng hoặc lỗi giao diện quản trị không trực tiếp làm dừng luồng tiếp nhận tin nhắn.'],['FastAPI và Pydantic: định nghĩa API, kiểm tra dữ liệu.','React và TypeScript: giao diện quản trị có kiểu dữ liệu rõ ràng.','PostgreSQL và Alembic: lưu trữ bền vững, quản lý thay đổi lược đồ.','Dify/LLM/RAG: tầng suy luận và kho tri thức.','Docker Compose: triển khai các dịch vụ nhất quán.']),
('','1.5. Khảo sát bài toán tại doanh nghiệp',['Qua khảo sát, doanh nghiệp cần một nền tảng cho nhiều chủ shop, mỗi shop có dữ liệu, bot và kênh kết nối riêng. Chủ shop mong muốn quy trình tạo bot đơn giản, có thể tải tài liệu, thử câu trả lời trước khi công khai và theo dõi mức sử dụng. Quản trị viên cần kiểm soát tài khoản, gói dịch vụ và hóa đơn.','Các ràng buộc chính gồm bảo vệ token kênh, chống xử lý sự kiện trùng, phản hồi ổn định khi dịch vụ AI chậm, cách ly dữ liệu giữa các khách hàng và khả năng mở rộng kênh.']),
('CHƯƠNG 2. PHÂN TÍCH VÀ THIẾT KẾ HỆ THỐNG','2.1. Phân tích tác nhân và yêu cầu',['Hệ thống có ba tác nhân chính: khách hàng cuối gửi tin nhắn; chủ shop cấu hình bot và dữ liệu; quản trị viên vận hành nền tảng. Ngoài ra còn có các hệ thống ngoài như nền tảng nhắn tin, dịch vụ AI và cổng cơ sở dữ liệu.','Yêu cầu chức năng được nhóm theo vòng đời: đăng ký và xác thực; tạo bot; quản lý kho tri thức; chat thử; kết nối kênh; xử lý webhook; theo dõi token; quản lý gói và hóa đơn.'],['Chủ shop chỉ được truy cập tài nguyên thuộc quyền sở hữu.','Webhook phải xác thực nguồn gửi và chống lặp.','Bot có thể tạm dừng, kích hoạt lại hoặc xóa có kiểm soát.','Hệ thống lưu chi tiết sử dụng để báo cáo và tính phí.']),
('','2.2. Yêu cầu phi chức năng',['Về bảo mật, mật khẩu được băm, token được mã hóa và API áp dụng phân quyền theo vai trò. Về hiệu năng, webhook cần trả xác nhận sớm và chuyển tác vụ dài sang xử lý nền. Về tin cậy, lời gọi dịch vụ ngoài có timeout, retry giới hạn và thông báo dự phòng.','Về bảo trì, các module dùng chung được tách khỏi adapter kênh; cấu hình đặt trong biến môi trường; thay đổi dữ liệu dùng migration. Hệ thống cần có health check, log có cấu trúc và khả năng giám sát.']),
('','2.3. Kiến trúc tổng thể',['Kiến trúc gồm trình duyệt của chủ shop, SPA quản trị, API quản trị, tiến trình webhook, PostgreSQL, dịch vụ Dify và các nền tảng nhắn tin. Hai tiến trình backend dùng chung lớp mô hình, repository, billing, security và client tích hợp.','Khi khách gửi tin nhắn, nền tảng gọi webhook. Hệ thống xác thực sự kiện, tìm bot theo định danh kênh, kiểm tra trạng thái và hạn mức, lấy hội thoại, gọi AI, gửi trả lời và ghi nhận token.'],['Hình 2.1. Kiến trúc tổng thể: Kênh chat → Webhook/API → CSDL và Dify → phản hồi.']),
('','2.4. Thiết kế dữ liệu',['Các thực thể cốt lõi gồm Customer, Bot, FanpageLink, KnowledgeDocument, ConversationMapping, ProcessedMessage, UsageLog, MonthlyUsage, PricingPlan và MonthlyInvoice. Quan hệ chủ sở hữu giúp cách ly dữ liệu theo khách hàng.','Bộ đếm MonthlyUsage được cập nhật bằng upsert để kiểm tra hạn mức theo thời gian gần thực, trong khi UsageLog giữ chi tiết phục vụ truy vết và lập hóa đơn. Khóa duy nhất trên message_id góp phần bảo đảm một sự kiện chỉ được tính một lần.']),
('','2.5. Thiết kế luồng xử lý tin nhắn',['Webhook xác thực chữ ký và kiểm tra idempotency trước khi xác nhận HTTP 200. Công việc gọi AI được thực hiện nền để tránh nền tảng gửi lại do timeout. Sau đó hệ thống định tuyến sự kiện đến bot, kiểm tra trạng thái khách hàng và hạn mức, tải ngữ cảnh hội thoại rồi gọi dịch vụ AI.','Chỉ khi nhận được thông tin usage hợp lệ, hệ thống mới ghi token. Nếu dịch vụ AI lỗi, người dùng nhận thông báo dự phòng; lỗi được ghi lại nhưng không làm rò rỉ khóa hoặc nội dung nhạy cảm.'],['Hình 2.2. Luồng: xác thực → chống lặp → định tuyến → kiểm tra quyền/hạn mức → gọi AI → gửi trả lời → ghi usage.']),
('','2.6. Thiết kế kho tri thức và cấp phát bot',['Khi tạo bot, hệ thống lưu cấu hình, tạo dataset riêng và có thể tạo ứng dụng AI riêng. Trạng thái cấp phát chuyển qua pending, provisioning, kb_ready, ready hoặc error. Giao diện thăm dò trạng thái để hiển thị tiến độ và cho phép thử lại.','Tài liệu có thể đến từ file, văn bản hoặc cặp hỏi - đáp. Sau khi tải lên, dữ liệu được lập chỉ mục; chức năng hit-test giúp kiểm tra đoạn truy xuất trước khi bot được đưa vào sử dụng.']),
('','2.7. Thiết kế bảo mật và phân quyền',['JWT xác thực phiên đăng nhập, còn dependency phân quyền kiểm tra vai trò và quyền sở hữu tài nguyên. Mật khẩu dùng bcrypt; token kênh và khóa dịch vụ dùng Fernet trước khi ghi cơ sở dữ liệu. OAuth state có chữ ký và thời hạn ngắn để chống giả mạo yêu cầu.','Webhook Facebook được kiểm tra HMAC-SHA256. Các secret không được trả về frontend hoặc ghi vào log. Ở tầng mạng, TLS được kết thúc tại reverse proxy và cổng dịch vụ chỉ mở cho thành phần cần thiết.']),
('','2.8. Thiết kế giao diện và API',['Giao diện được tổ chức theo các luồng: đăng nhập; dashboard; wizard tạo bot; quản lý kho tri thức; kết nối Fanpage; theo dõi sử dụng; quản trị khách hàng và hóa đơn. Wizard chia nhiệm vụ phức tạp thành năm bước để giảm tải nhận thức.','API sử dụng JSON và quy ước HTTP rõ ràng. Schema Pydantic là nguồn kiểm tra đầu vào; kiểu TypeScript tương ứng giúp giảm sai lệch giữa frontend và backend. Các phản hồi lỗi cần có mã trạng thái phù hợp và thông điệp có thể hành động.']),
('CHƯƠNG 3. CÀI ĐẶT, KIỂM THỬ VÀ KẾT QUẢ','3.1. Môi trường và tổ chức mã nguồn',['Mã nguồn được tổ chức thành backend Python, frontend React, migrations và tài liệu. Backend có nhóm route quản trị, adapter webhook và service tích hợp. Frontend được build thành tài nguyên tĩnh để phục vụ cùng API quản trị.','Môi trường phát triển sử dụng biến cấu hình tách biệt khỏi mã nguồn. Dockerfile nhiều giai đoạn build frontend bằng Node và đóng gói runtime Python; Docker Compose khởi chạy các tiến trình cần thiết.']),
('','3.2. Cài đặt chức năng quản lý bot',['Chức năng bot hỗ trợ tạo, đọc, cập nhật, thay đổi trạng thái và xóa. Khi tạo bot, hệ thống kiểm tra hạn mức số bot theo gói, lưu cấu hình persona và khởi tạo tác vụ cấp phát. Chủ shop có thể chat thử trước khi kết nối kênh công khai.','Thiết kế trạng thái giúp giao diện phản ánh chính xác quá trình xử lý dài. Khi lỗi, thông tin lỗi được lưu để hỗ trợ chẩn đoán và nút thử lại thực hiện theo hướng idempotent.']),
('','3.3. Cài đặt kho tri thức và RAG',['Người dùng có thể nạp nội dung dạng file, văn bản hoặc hỏi - đáp. Backend kiểm tra quyền sở hữu bot, chuyển dữ liệu sang Dataset API và theo dõi trạng thái lập chỉ mục. Danh sách tài liệu hiển thị nguồn và trạng thái để người dùng biết dữ liệu đã sẵn sàng hay chưa.','Trong hội thoại, câu hỏi được dùng để truy xuất các đoạn liên quan. Prompt kết hợp vai trò bot, dữ liệu shop và ngữ cảnh truy xuất; câu trả lời cần ưu tiên thông tin có căn cứ và thừa nhận khi chưa đủ dữ liệu.']),
('','3.4. Cài đặt tích hợp đa kênh',['Adapter kênh chuyển payload đặc thù thành mô hình sự kiện chung rồi gọi lớp xử lý hội thoại. Facebook được triển khai theo mô hình nhiều khách hàng thông qua liên kết page-bot; Telegram và Zalo có thể tiếp tục nâng cấp theo cùng nguyên tắc.','Cơ chế mapping lưu conversation_id theo nền tảng và người dùng, nhờ đó cuộc trò chuyện giữ được ngữ cảnh. Lệnh reset hoặc hành động tương đương xóa liên kết hội thoại để bắt đầu phiên mới.']),
('','3.5. Kế hoạch kiểm thử',['Kiểm thử được xây dựng theo các lớp: đơn vị cho hàm nghiệp vụ; tích hợp cho repository và API; kiểm thử hợp đồng với payload webhook; kiểm thử giao diện cho luồng người dùng; và kiểm thử an toàn cho xác thực, phân quyền, chống lặp. Dữ liệu kiểm thử phải tách khỏi dữ liệu thật.','Tiêu chí chấp nhận ưu tiên các luồng rủi ro cao: đăng nhập, cách ly tenant, tạo bot, nạp tri thức, xử lý tin nhắn, ghi usage và chặn khi vượt hạn mức.']),
('','3.6. Kịch bản và kết quả kiểm thử',['Các kịch bản đại diện gồm: đăng nhập đúng/sai; truy cập bot của người khác; tạo bot hợp lệ; tải tài liệu; webhook sai chữ ký; gửi lại cùng message_id; dịch vụ AI timeout; vượt hard cap; kết nối và ngắt Fanpage.','Kết quả kiểm tra mã nguồn và luồng chức năng cho thấy kiến trúc đáp ứng các yêu cầu cốt lõi. Trước khi nghiệm thu thực tế cần chạy lại toàn bộ test với khóa sandbox, cơ sở dữ liệu PostgreSQL và webhook HTTPS của doanh nghiệp.'],['Đăng nhập hợp lệ: hệ thống cấp JWT và trả thông tin người dùng.','Truy cập chéo tenant: bị từ chối.','Sự kiện trùng: không tạo câu trả lời/usage lần hai.','AI timeout: trả thông báo dự phòng, không làm chết webhook.','Vượt hạn mức: bot gửi thông báo tạm ngừng theo cấu hình.']),
('','3.7. Đánh giá kết quả đạt được',['Đề tài đã hình thành nền tảng kỹ thuật cho chatbot đa kênh: có quản lý khách hàng và bot, kho tri thức, tích hợp kênh, cơ chế hội thoại, theo dõi token, gói cước và bảo mật token. Kiến trúc module hóa tạo điều kiện mở rộng và bảo trì.','Hạn chế còn lại gồm phụ thuộc dịch vụ AI, chất lượng trả lời phụ thuộc dữ liệu, một số kênh còn ở chế độ legacy, thanh toán chưa tự động và hệ thống quan sát chưa đầy đủ. Các hạn chế này là cơ sở cho lộ trình phát triển tiếp theo.'])]

for idx,item in enumerate(pages):
    if idx>0: new_page(doc)
    ch,sub,ps,*rest=item
    if ch: heading(doc,ch,1)
    simple_page(doc,sub,ps,rest[0] if rest else None,2)

new_page(doc); heading(doc,'KẾT LUẬN VÀ KIẾN NGHỊ',1)
simple_page(doc,'1. Kết luận',['Trong thời gian thực tập, sinh viên đã khảo sát bài toán hỗ trợ khách hàng, nghiên cứu LLM và RAG, phân tích yêu cầu, thiết kế kiến trúc và tham gia xây dựng nguyên mẫu chatbot đa kênh. Kết quả đáp ứng mục tiêu chính: quản lý nhiều khách hàng, tạo bot, quản lý tri thức, tích hợp kênh, xử lý hội thoại và theo dõi sử dụng.','Quá trình thực hiện giúp củng cố kiến thức về phát triển API, thiết kế dữ liệu, frontend, bảo mật, Docker và phối hợp mã nguồn. Đồng thời, sinh viên rèn luyện kỹ năng đọc tài liệu, chia nhỏ nhiệm vụ, kiểm thử, ghi nhận vấn đề và trao đổi trong môi trường doanh nghiệp.'],level=2)
simple_page(doc,'2. Kiến nghị và hướng phát triển',['Hệ thống nên tiếp tục được hoàn thiện theo hướng nâng mức sẵn sàng vận hành, đo lường chất lượng câu trả lời và tăng khả năng tự phục vụ cho chủ shop.'],['Chuẩn hóa multi-tenant cho Telegram và Zalo theo mô hình Facebook.','Bổ sung hàng đợi tác vụ, giám sát, cảnh báo và dashboard độ trễ/lỗi.','Tích hợp cổng thanh toán và đối soát hóa đơn tự động.','Xây dựng bộ đánh giá RAG, phản hồi người dùng và cơ chế chuyển tiếp nhân viên.','Tăng cường kiểm thử tải, kiểm thử xâm nhập và quy trình sao lưu/khôi phục.'],2)

new_page(doc); heading(doc,'TÀI LIỆU THAM KHẢO',1)
refs=['[1] FastAPI, “FastAPI Documentation,” https://fastapi.tiangolo.com/ (truy cập tháng 8/2026).','[2] PostgreSQL Global Development Group, “PostgreSQL Documentation,” https://www.postgresql.org/docs/.','[3] React, “React Documentation,” https://react.dev/.','[4] Docker Inc., “Docker Documentation,” https://docs.docker.com/.','[5] Meta, “Messenger Platform Documentation,” https://developers.facebook.com/docs/messenger-platform/.','[6] Dify, “Dify Documentation,” https://docs.dify.ai/.','[7] Lewis, P. et al. (2020), “Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks,” Advances in Neural Information Processing Systems.','[8] OWASP Foundation, “OWASP API Security Top 10,” https://owasp.org/www-project-api-security/.','[9] Tài liệu thiết kế hệ thống và mã nguồn dự án chatbot đa kênh tại đơn vị thực tập, phiên bản 2026.']
for r in refs: para(doc,r,align=WD_ALIGN_PARAGRAPH.LEFT)

new_page(doc); heading(doc,'PHỤ LỤC A. NHẬT KÝ THỰC TẬP',1)
t=doc.add_table(rows=1,cols=5); t.style='Table Grid'; t.alignment=WD_TABLE_ALIGNMENT.CENTER
heads=['Tuần/Thời gian','Công việc thực hiện','Kết quả','Khó khăn/Hướng xử lý','Xác nhận']
for i,h in enumerate(heads): t.cell(0,i).text=h; shade(t.cell(0,i),'D9EAF7')
rows=[('Tuần 1','Tìm hiểu doanh nghiệp, quy trình và yêu cầu đề tài.','Xác định phạm vi, tác nhân và mục tiêu.','Làm rõ thuật ngữ và luồng nghiệp vụ.',''),('Tuần 2','Khảo sát chatbot, LLM, RAG, webhook.','Tổng hợp cơ sở lý thuyết.','Đọc tài liệu chính thức, ghi chú nguồn.',''),('Tuần 3','Phân tích yêu cầu và use case.','Danh sách yêu cầu chức năng/phi chức năng.','Trao đổi với người hướng dẫn.',''),('Tuần 4','Thiết kế kiến trúc và dữ liệu.','Sơ đồ module, mô hình dữ liệu.','Rà soát cách ly tenant và bảo mật.',''),('Tuần 5','Cài đặt API quản lý bot và xác thực.','Hoàn thiện luồng CRUD, JWT.','Kiểm tra quyền sở hữu tài nguyên.',''),('Tuần 6','Cài đặt kho tri thức và tích hợp AI.','Nạp dữ liệu, chat thử.','Xử lý timeout và trạng thái indexing.',''),('Tuần 7','Tích hợp webhook/kênh nhắn tin.','Nhận và trả lời sự kiện.','Bổ sung chữ ký và idempotency.',''),('Tuần 8','Xây dựng giao diện quản trị.','Wizard, dashboard và quản lý bot.','Đồng bộ kiểu dữ liệu frontend/backend.',''),('Tuần 9','Kiểm thử, sửa lỗi và hoàn thiện tài liệu.','Bộ kịch bản và kết quả kiểm thử.','Kiểm tra lại luồng rủi ro cao.',''),('Tuần 10','Viết báo cáo và chuẩn bị bảo vệ.','Hoàn thiện báo cáo, slide demo.','Tiếp thu góp ý của GVHD/doanh nghiệp.','')]
for row in rows:
    c=t.add_row().cells
    for i,v in enumerate(row): c[i].text=v
for row in t.rows:
    for c in row.cells:
        c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
        for p in c.paragraphs:
            p.paragraph_format.space_after=Pt(2); p.paragraph_format.line_spacing=1.15
            for r in p.runs: set_font(r,10)

new_page(doc); heading(doc,'PHỤ LỤC B. PHIẾU TỰ ĐÁNH GIÁ VÀ CHECKLIST HOÀN THIỆN',1)
for x in ['Đã thay toàn bộ trường [ĐIỀN ...] và thông tin trong ngoặc vuông.','Đã cập nhật mục lục, danh mục hình/bảng và số trang bằng Ctrl+A, F9.','Đã bổ sung ảnh chụp giao diện, sơ đồ và kết quả kiểm thử thực tế.','Đã kiểm tra nguồn trích dẫn, không sao chép nội dung không ghi nguồn.','Đã xin chữ ký/xác nhận của đơn vị thực tập và giảng viên hướng dẫn.','Đã in một mặt A4, kiểm tra lề, phông Times New Roman 14 và giãn dòng 1,5.']: bullet(doc,'☐ '+x)

# Repeat table headers and set document update fields
for table in doc.tables:
    if table.rows:
        trPr=table.rows[0]._tr.get_or_add_trPr(); rep=OxmlElement('w:tblHeader'); rep.set(qn('w:val'),'true'); trPr.append(rep)
settings=doc.settings._element; upd=OxmlElement('w:updateFields'); upd.set(qn('w:val'),'true'); settings.append(upd)
doc.save(OUT)
print(OUT)
