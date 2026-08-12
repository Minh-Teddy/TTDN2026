param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Week2Out,
    [Parameter(Mandatory=$true)][string]$Week3Out,
    [Parameter(Mandatory=$true)][string]$RenderDir
)

$ErrorActionPreference = 'Stop'

function Replace-All([object]$document, [string]$oldText, [string]$newText) {
    $range = $document.Content
    $find = $range.Find
    $find.ClearFormatting()
    $find.Replacement.ClearFormatting()
    $find.Text = $oldText
    $find.Replacement.Text = $newText
    $find.Forward = $true
    $find.Wrap = 1
    $find.Format = $false
    $find.MatchCase = $true
    $find.MatchWholeWord = $false
    $find.MatchWildcards = $false
    if (-not $find.Execute($oldText, $true, $false, $false, $false, $false, $true, 1, $false, $newText, 2)) {
        throw "Không tìm thấy nội dung cần thay: $oldText"
    }
}

$commonOld = [ordered]@{
    'III. BÁO CÁO TIẾN ĐỘ TUẦN 1' = $null
    'Thời gian: Từ 20/07/2026 đến 26/07/2026' = $null
    'Khảo sát bài toán, xác định mục tiêu và phạm vi đề tài' = $null
    'Tìm hiểu hoạt động của hệ thống AI Chatbot; khảo sát cách tạo và vận hành Telegram Bot; xác định mục tiêu xây dựng chatbot có khả năng tự động tiếp nhận và trả lời tin nhắn của người dùng trên Telegram.' = $null
    'Tài liệu khảo sát; mô tả mục tiêu và phạm vi đề tài.' = $null
    '80%' = $null
    'Phân tích yêu cầu hệ thống' = $null
    'Xác định các chức năng chính: tạo và kết nối Telegram Bot, quản lý token, tiếp nhận tin nhắn qua webhook, xử lý nội dung bằng AI, gửi phản hồi và quản lý trạng thái kết nối bot.' = $null
    'Danh sách yêu cầu chức năng và phi chức năng của hệ thống.' = $null
    '60%' = $null
    'Thiết kế sơ bộ hệ thống và cơ sở dữ liệu' = $null
    'Tìm hiểu kiến trúc của dự án; xác định các thành phần frontend, backend, cơ sở dữ liệu, Telegram Bot API và dịch vụ AI; thiết kế sơ bộ dữ liệu lưu thông tin bot, người dùng và hội thoại.' = $null
    'Sơ đồ kiến trúc hệ thống; sơ đồ luồng xử lý tin nhắn; mô hình dữ liệu sơ bộ.' = $null
    '50%' = $null
    'Lựa chọn công nghệ và chuẩn bị môi trường phát triển' = $null
    'Lựa chọn React cho giao diện, FastAPI cho backend, PostgreSQL để lưu trữ dữ liệu, Dify để xử lý AI và Docker để triển khai; đọc cấu trúc mã nguồn và thiết lập dự án trên máy cá nhân.' = $null
    'Source code dự án; cấu trúc thư mục; môi trường phát triển đã được thiết lập.' = $null
    'Hoàn thành khảo sát và phân tích yêu cầu của hệ thống AI Chatbot tích hợp Telegram.' = $null
    'Xác định mục tiêu, phạm vi và các chức năng chính của hệ thống.' = $null
    'Tìm hiểu quy trình tạo Telegram Bot bằng BotFather và cơ chế hoạt động của webhook.' = $null
    'Phân tích sơ bộ luồng tiếp nhận, xử lý và phản hồi tin nhắn Telegram bằng AI.' = $null
    'Tìm hiểu cấu trúc dự án sử dụng React, FastAPI, PostgreSQL, Dify và Docker.' = $null
    '☐ Source code     ☐ Cơ sở dữ liệu     ☐ UML/ERD     ☐ API     ☐ Giao diện     ☐ Dataset' = $null
    '☐ Model AI/ML     ☐ Kết quả thực nghiệm     ☐ Test case     ☐ Báo cáo     ☐ Link demo (localhost chưa deploy công khai)     ☐ Khác: ........................' = $null
    'Chưa bắt đầu viết nội dung báo cáo đồ án.' = $null
    'Chưa hoàn thiện toàn bộ chức năng kết nối và quản lý Telegram Bot.' = $null
    'Chưa kiểm thử đầy đủ quá trình đăng ký và xác thực webhook.' = $null
    'Chưa hoàn thiện giao diện quản lý kết nối Telegram.' = $null
    'Chưa xử lý đầy đủ các loại tin nhắn và trường hợp lỗi từ Telegram Bot API.' = $null
    'Chưa có nhiều kinh nghiệm làm việc với Telegram Bot API và webhook.' = $null
    'Cần tìm hiểu thêm về phương pháp xác thực yêu cầu gửi từ Telegram.' = $null
    'Gặp khó khăn trong việc quản lý token bot và bảo đảm an toàn thông tin.' = $null
    'Cần nghiên cứu thêm cách phân tách dữ liệu giữa nhiều Telegram Bot và nhiều người dùng.' = $null
    'Việc kết nối các thành phần Telegram, backend, cơ sở dữ liệu và Dify cần được kiểm thử kỹ..' = $null
    'Hoàn thiện chức năng nhập, kiểm tra và lưu token Telegram Bot.' = $null
    'Xây dựng API kết nối, xem trạng thái, kết nối lại và ngắt kết nối Telegram Bot.' = $null
    'Hoàn thiện webhook để tiếp nhận tin nhắn từ Telegram.' = $null
    'Kết nối webhook với Dify để xử lý và tạo câu trả lời tự động.' = $null
    'Hoàn thiện giao diện quản lý kết nối Telegram trên trang quản trị.' = $null
    'Ngày 26 tháng 07 năm 2026' = $null
}

$week2 = [ordered]@{
    'III. BÁO CÁO TIẾN ĐỘ TUẦN 1' = 'III. BÁO CÁO TIẾN ĐỘ TUẦN 2'
    'Thời gian: Từ 20/07/2026 đến 26/07/2026' = 'Thời gian: Từ 27/07/2026 đến 02/08/2026'
    'Khảo sát bài toán, xác định mục tiêu và phạm vi đề tài' = 'Hoàn thiện chức năng quản lý token Telegram Bot'
    'Tìm hiểu hoạt động của hệ thống AI Chatbot; khảo sát cách tạo và vận hành Telegram Bot; xác định mục tiêu xây dựng chatbot có khả năng tự động tiếp nhận và trả lời tin nhắn của người dùng trên Telegram.' = 'Xây dựng luồng nhập token, kiểm tra thông tin bot qua Telegram Bot API và lưu cấu hình kết nối; bổ sung kiểm tra dữ liệu đầu vào và thông báo khi token không hợp lệ.'
    'Tài liệu khảo sát; mô tả mục tiêu và phạm vi đề tài.' = 'Mã nguồn xử lý token; dữ liệu cấu hình bot; ảnh chụp kết quả kiểm tra token.'
    '80%' = '90%'
    'Phân tích yêu cầu hệ thống' = 'Xây dựng API kết nối và quản lý trạng thái bot'
    'Xác định các chức năng chính: tạo và kết nối Telegram Bot, quản lý token, tiếp nhận tin nhắn qua webhook, xử lý nội dung bằng AI, gửi phản hồi và quản lý trạng thái kết nối bot.' = 'Cài đặt các API kết nối, xem trạng thái, đăng ký lại webhook và ngắt kết nối Telegram Bot; đồng bộ tên, username, ID và trạng thái của bot với cơ sở dữ liệu.'
    'Danh sách yêu cầu chức năng và phi chức năng của hệ thống.' = 'API quản lý Telegram Bot; mô tả request/response; bản ghi trạng thái kết nối.'
    '60%' = '85%'
    'Thiết kế sơ bộ hệ thống và cơ sở dữ liệu' = 'Hoàn thiện webhook tiếp nhận tin nhắn Telegram'
    'Tìm hiểu kiến trúc của dự án; xác định các thành phần frontend, backend, cơ sở dữ liệu, Telegram Bot API và dịch vụ AI; thiết kế sơ bộ dữ liệu lưu thông tin bot, người dùng và hội thoại.' = 'Xây dựng endpoint webhook, xác thực secret token, trích xuất chat ID và nội dung tin nhắn; bổ sung xử lý lệnh cơ bản và phản hồi an toàn khi dữ liệu không hợp lệ.'
    'Sơ đồ kiến trúc hệ thống; sơ đồ luồng xử lý tin nhắn; mô hình dữ liệu sơ bộ.' = 'Mã nguồn webhook; nhật ký nhận tin nhắn; kết quả thử nghiệm gửi và nhận trên Telegram.'
    '50%' = '80%'
    'Lựa chọn công nghệ và chuẩn bị môi trường phát triển' = 'Tích hợp dịch vụ AI và giao diện quản lý kết nối'
    'Lựa chọn React cho giao diện, FastAPI cho backend, PostgreSQL để lưu trữ dữ liệu, Dify để xử lý AI và Docker để triển khai; đọc cấu trúc mã nguồn và thiết lập dự án trên máy cá nhân.' = 'Kết nối nội dung từ webhook đến Dify để sinh câu trả lời; xây dựng giao diện nhập token, hiển thị bot đã kết nối, đăng ký lại webhook và ngắt kết nối trên trang quản trị.'
    'Source code dự án; cấu trúc thư mục; môi trường phát triển đã được thiết lập.' = 'Mã nguồn tích hợp Dify; giao diện quản lý Telegram; video/ảnh demo luồng trả lời.'
    'Hoàn thành khảo sát và phân tích yêu cầu của hệ thống AI Chatbot tích hợp Telegram.' = 'Hoàn thiện luồng nhập, kiểm tra và lưu token Telegram Bot.'
    'Xác định mục tiêu, phạm vi và các chức năng chính của hệ thống.' = 'Xây dựng API kết nối, xem trạng thái, đăng ký lại webhook và ngắt kết nối bot.'
    'Tìm hiểu quy trình tạo Telegram Bot bằng BotFather và cơ chế hoạt động của webhook.' = 'Hoàn thiện webhook có xác thực để tiếp nhận tin nhắn Telegram.'
    'Phân tích sơ bộ luồng tiếp nhận, xử lý và phản hồi tin nhắn Telegram bằng AI.' = 'Kết nối webhook với Dify và gửi câu trả lời trở lại người dùng.'
    'Tìm hiểu cấu trúc dự án sử dụng React, FastAPI, PostgreSQL, Dify và Docker.' = 'Hoàn thiện giao diện quản lý kết nối Telegram trên trang quản trị.'
    '☐ Source code     ☐ Cơ sở dữ liệu     ☐ UML/ERD     ☐ API     ☐ Giao diện     ☐ Dataset' = '☒ Source code     ☒ Cơ sở dữ liệu     ☐ UML/ERD     ☒ API     ☒ Giao diện     ☐ Dataset'
    '☐ Model AI/ML     ☐ Kết quả thực nghiệm     ☐ Test case     ☐ Báo cáo     ☐ Link demo (localhost chưa deploy công khai)     ☐ Khác: ........................' = '☐ Model AI/ML     ☒ Kết quả thực nghiệm     ☐ Test case     ☐ Báo cáo     ☒ Link demo (localhost)     ☐ Khác: ........................'
    'Chưa bắt đầu viết nội dung báo cáo đồ án.' = 'Chưa hoàn thiện tài liệu thiết kế chi tiết và nội dung báo cáo đồ án.'
    'Chưa hoàn thiện toàn bộ chức năng kết nối và quản lý Telegram Bot.' = 'Chức năng quản lý nhiều Telegram Bot và phân tách dữ liệu theo người dùng chưa hoàn thiện.'
    'Chưa kiểm thử đầy đủ quá trình đăng ký và xác thực webhook.' = 'Chưa kiểm thử đầy đủ webhook trong các tình huống token sai, secret sai và mất kết nối mạng.'
    'Chưa hoàn thiện giao diện quản lý kết nối Telegram.' = 'Giao diện chưa có đầy đủ trạng thái tải, trạng thái lỗi và hướng dẫn xử lý sự cố.'
    'Chưa xử lý đầy đủ các loại tin nhắn và trường hợp lỗi từ Telegram Bot API.' = 'Mới ưu tiên tin nhắn văn bản; ảnh, tệp, sticker và tin nhắn quá dài chưa được xử lý đầy đủ.'
    'Chưa có nhiều kinh nghiệm làm việc với Telegram Bot API và webhook.' = 'Việc kiểm thử webhook cần URL HTTPS công khai và phụ thuộc môi trường mạng.'
    'Cần tìm hiểu thêm về phương pháp xác thực yêu cầu gửi từ Telegram.' = 'Cần bảo đảm secret webhook và token bot không xuất hiện trong log hoặc phản hồi lỗi.'
    'Gặp khó khăn trong việc quản lý token bot và bảo đảm an toàn thông tin.' = 'Khó đồng bộ chính xác trạng thái giữa Telegram, backend và giao diện khi đăng ký lại webhook.'
    'Cần nghiên cứu thêm cách phân tách dữ liệu giữa nhiều Telegram Bot và nhiều người dùng.' = 'Thiết kế phân tách dữ liệu cho nhiều khách hàng cần bổ sung ràng buộc và chỉ mục cơ sở dữ liệu.'
    'Việc kết nối các thành phần Telegram, backend, cơ sở dữ liệu và Dify cần được kiểm thử kỹ..' = 'Thời gian phản hồi của Dify và lỗi từ dịch vụ ngoài cần cơ chế timeout, ghi log và fallback phù hợp.'
    'Hoàn thiện chức năng nhập, kiểm tra và lưu token Telegram Bot.' = 'Hoàn thiện mô hình dữ liệu và cơ chế phân tách nhiều bot, nhiều người dùng.'
    'Xây dựng API kết nối, xem trạng thái, kết nối lại và ngắt kết nối Telegram Bot.' = 'Bổ sung mã hóa token, băm secret webhook và giới hạn dữ liệu theo tài khoản.'
    'Hoàn thiện webhook để tiếp nhận tin nhắn từ Telegram.' = 'Hoàn thiện quản lý ngữ cảnh hội thoại và các lệnh /start, /help, /reset.'
    'Kết nối webhook với Dify để xử lý và tạo câu trả lời tự động.' = 'Bổ sung xử lý lỗi, timeout và các trường hợp tin nhắn không phải văn bản.'
    'Hoàn thiện giao diện quản lý kết nối Telegram trên trang quản trị.' = 'Viết test case tích hợp và cập nhật tài liệu thiết kế hệ thống.'
    'Ngày 26 tháng 07 năm 2026' = 'Ngày 02 tháng 08 năm 2026'
}

$week3 = [ordered]@{
    'III. BÁO CÁO TIẾN ĐỘ TUẦN 1' = 'III. BÁO CÁO TIẾN ĐỘ TUẦN 3'
    'Thời gian: Từ 20/07/2026 đến 26/07/2026' = 'Thời gian: Từ 03/08/2026 đến 09/08/2026'
    'Khảo sát bài toán, xác định mục tiêu và phạm vi đề tài' = 'Hoàn thiện mô hình dữ liệu Telegram đa người dùng'
    'Tìm hiểu hoạt động của hệ thống AI Chatbot; khảo sát cách tạo và vận hành Telegram Bot; xác định mục tiêu xây dựng chatbot có khả năng tự động tiếp nhận và trả lời tin nhắn của người dùng trên Telegram.' = 'Bổ sung bảng liên kết Telegram Bot với chatbot và tài khoản; lưu bot ID, tên, username, trạng thái và phạm vi webhook; thêm ràng buộc để tránh trùng liên kết.'
    'Tài liệu khảo sát; mô tả mục tiêu và phạm vi đề tài.' = 'Migration cơ sở dữ liệu; mô hình dữ liệu cập nhật; dữ liệu thử nghiệm nhiều bot.'
    '80%' = '90%'
    'Phân tích yêu cầu hệ thống' = 'Tăng cường bảo mật token và webhook'
    'Xác định các chức năng chính: tạo và kết nối Telegram Bot, quản lý token, tiếp nhận tin nhắn qua webhook, xử lý nội dung bằng AI, gửi phản hồi và quản lý trạng thái kết nối bot.' = 'Mã hóa token bot khi lưu trữ, băm secret webhook và xác thực header từ Telegram; giới hạn truy vấn theo tài khoản, chatbot và bot tương ứng để tránh truy cập chéo dữ liệu.'
    'Danh sách yêu cầu chức năng và phi chức năng của hệ thống.' = 'Mã nguồn bảo mật; migration tương thích; kết quả kiểm tra secret và phạm vi dữ liệu.'
    '60%' = '85%'
    'Thiết kế sơ bộ hệ thống và cơ sở dữ liệu' = 'Hoàn thiện xử lý hội thoại và phản hồi AI'
    'Tìm hiểu kiến trúc của dự án; xác định các thành phần frontend, backend, cơ sở dữ liệu, Telegram Bot API và dịch vụ AI; thiết kế sơ bộ dữ liệu lưu thông tin bot, người dùng và hội thoại.' = 'Quản lý định danh người dùng và hội thoại theo từng bot; tích hợp Dify để sinh câu trả lời; bổ sung trạng thái đang nhập, chia nhỏ phản hồi dài và xử lý các lệnh /start, /help, /reset.'
    'Sơ đồ kiến trúc hệ thống; sơ đồ luồng xử lý tin nhắn; mô hình dữ liệu sơ bộ.' = 'Mã nguồn xử lý hội thoại; log trao đổi; kịch bản kiểm thử lệnh và phản hồi dài.'
    '50%' = '85%'
    'Lựa chọn công nghệ và chuẩn bị môi trường phát triển' = 'Kiểm thử tích hợp và hoàn thiện giao diện'
    'Lựa chọn React cho giao diện, FastAPI cho backend, PostgreSQL để lưu trữ dữ liệu, Dify để xử lý AI và Docker để triển khai; đọc cấu trúc mã nguồn và thiết lập dự án trên máy cá nhân.' = 'Kiểm thử luồng kết nối, đăng ký lại webhook, ngắt kết nối và nhắn tin; hoàn thiện hiển thị tên, username, trạng thái bot cùng thông báo thành công hoặc lỗi trên giao diện.'
    'Source code dự án; cấu trúc thư mục; môi trường phát triển đã được thiết lập.' = 'Bộ test tích hợp; ảnh/video demo; giao diện và API đã hiệu chỉnh.'
    'Hoàn thành khảo sát và phân tích yêu cầu của hệ thống AI Chatbot tích hợp Telegram.' = 'Hoàn thiện mô hình dữ liệu Telegram theo hướng đa người dùng và đa bot.'
    'Xác định mục tiêu, phạm vi và các chức năng chính của hệ thống.' = 'Bổ sung mã hóa token, băm secret webhook và kiểm soát phạm vi truy cập.'
    'Tìm hiểu quy trình tạo Telegram Bot bằng BotFather và cơ chế hoạt động của webhook.' = 'Hoàn thiện quản lý ngữ cảnh hội thoại và xử lý các lệnh cơ bản.'
    'Phân tích sơ bộ luồng tiếp nhận, xử lý và phản hồi tin nhắn Telegram bằng AI.' = 'Cải thiện luồng gọi Dify, phản hồi dài, timeout và thông báo lỗi.'
    'Tìm hiểu cấu trúc dự án sử dụng React, FastAPI, PostgreSQL, Dify và Docker.' = 'Kiểm thử tích hợp và hoàn thiện giao diện quản lý Telegram Bot.'
    '☐ Source code     ☐ Cơ sở dữ liệu     ☐ UML/ERD     ☐ API     ☐ Giao diện     ☐ Dataset' = '☒ Source code     ☒ Cơ sở dữ liệu     ☒ UML/ERD     ☒ API     ☒ Giao diện     ☐ Dataset'
    '☐ Model AI/ML     ☐ Kết quả thực nghiệm     ☐ Test case     ☐ Báo cáo     ☐ Link demo (localhost chưa deploy công khai)     ☐ Khác: ........................' = '☐ Model AI/ML     ☒ Kết quả thực nghiệm     ☒ Test case     ☒ Báo cáo     ☒ Link demo (localhost)     ☐ Khác: ........................'
    'Chưa bắt đầu viết nội dung báo cáo đồ án.' = 'Báo cáo đồ án mới hoàn thiện phần phân tích và thiết kế, chưa viết đầy đủ phần cài đặt.'
    'Chưa hoàn thiện toàn bộ chức năng kết nối và quản lý Telegram Bot.' = 'Chưa hỗ trợ đầy đủ ảnh, tệp, sticker và các loại cập nhật đặc biệt từ Telegram.'
    'Chưa kiểm thử đầy đủ quá trình đăng ký và xác thực webhook.' = 'Chưa thực hiện kiểm thử tải và đo thời gian phản hồi khi nhiều người dùng nhắn đồng thời.'
    'Chưa hoàn thiện giao diện quản lý kết nối Telegram.' = 'Giao diện cần bổ sung xác nhận thao tác và thông tin chẩn đoán khi webhook lỗi.'
    'Chưa xử lý đầy đủ các loại tin nhắn và trường hợp lỗi từ Telegram Bot API.' = 'Chưa triển khai môi trường công khai ổn định để kiểm thử xuyên suốt ngoài localhost.'
    'Chưa có nhiều kinh nghiệm làm việc với Telegram Bot API và webhook.' = 'Migration phải tương thích với dữ liệu liên kết Telegram đã có từ phiên bản trước.'
    'Cần tìm hiểu thêm về phương pháp xác thực yêu cầu gửi từ Telegram.' = 'Cần cân bằng giữa ghi log đủ để chẩn đoán và không làm lộ token hoặc secret.'
    'Gặp khó khăn trong việc quản lý token bot và bảo đảm an toàn thông tin.' = 'Ngữ cảnh hội thoại phải được phân tách chính xác theo bot và người dùng Telegram.'
    'Cần nghiên cứu thêm cách phân tách dữ liệu giữa nhiều Telegram Bot và nhiều người dùng.' = 'Các lỗi mạng và giới hạn từ Telegram hoặc Dify làm kết quả kiểm thử chưa ổn định.'
    'Việc kết nối các thành phần Telegram, backend, cơ sở dữ liệu và Dify cần được kiểm thử kỹ..' = 'Cần bổ sung thêm dữ liệu và kịch bản hội thoại thực tế để đánh giá chất lượng tư vấn.'
    'Hoàn thiện chức năng nhập, kiểm tra và lưu token Telegram Bot.' = 'Bổ sung xử lý ảnh, tệp, sticker và thông báo hướng dẫn phù hợp.'
    'Xây dựng API kết nối, xem trạng thái, kết nối lại và ngắt kết nối Telegram Bot.' = 'Xây dựng bộ test tự động cho API, webhook và phân tách dữ liệu nhiều bot.'
    'Hoàn thiện webhook để tiếp nhận tin nhắn từ Telegram.' = 'Đo thời gian phản hồi, kiểm thử lỗi mạng và tối ưu cơ chế timeout/retry.'
    'Kết nối webhook với Dify để xử lý và tạo câu trả lời tự động.' = 'Hoàn thiện phần cài đặt, kiểm thử và đánh giá trong báo cáo đồ án.'
    'Hoàn thiện giao diện quản lý kết nối Telegram trên trang quản trị.' = 'Chuẩn bị triển khai demo công khai bằng Docker và rà soát bảo mật cấu hình.'
    'Ngày 26 tháng 07 năm 2026' = 'Ngày 09 tháng 08 năm 2026'
}

New-Item -ItemType Directory -Force $RenderDir | Out-Null
$sourceHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Source).Hash
Write-Output "SOURCE_SHA256=$sourceHash"

$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    foreach ($spec in @(@{Path=$Week2Out; Map=$week2}, @{Path=$Week3Out; Map=$week3})) {
        Copy-Item -LiteralPath $Source -Destination $spec.Path -Force
        $doc = $word.Documents.Open($spec.Path, $false, $false)
        try {
            foreach ($entry in $spec.Map.GetEnumerator()) {
                Replace-All $doc $entry.Key $entry.Value
            }
            $doc.Save()
            $pdfPath = Join-Path $RenderDir (([IO.Path]::GetFileNameWithoutExtension($spec.Path)) + '.pdf')
            $doc.ExportAsFixedFormat($pdfPath, 17)
            Write-Output ("CREATED={0};PAGES={1};PDF={2}" -f $spec.Path,$doc.ComputeStatistics(2),$pdfPath)
        }
        finally {
            $doc.Close(0)
            [Runtime.InteropServices.Marshal]::ReleaseComObject($doc) | Out-Null
        }
    }
}
finally {
    $word.Quit()
    [Runtime.InteropServices.Marshal]::ReleaseComObject($word) | Out-Null
}
