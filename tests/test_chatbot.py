"""
Education Management - Unit Tests for AI Chatbot Service (Chatbot)
Kiểm tra bộ phân loại ý định (Intent Classification), tìm kiếm mẫu văn bản và sinh câu trả lời.
"""

from django.test import TestCase

from chatbot.models import MauVanBan, LichSuChat
from chatbot.services import ChatbotNLPService, IntentType


class ChatbotServiceTestCase(TestCase):
    """Kiểm tra trợ lý ảo chatbot"""

    def setUp(self):
        # Tạo 2 mẫu văn bản mẫu
        MauVanBan.objects.create(
            ma_mau="MAU-QD-01",
            ten_mau="Quyết định ban hành quy chế làm việc cơ quan",
            loai_van_ban="Quyết định",
            linh_vuc="Tổ chức cán bộ",
            noi_dung_html="<p>QUYẾT ĐỊNH Ban hành quy chế làm việc...</p>",
            noi_dung_text="QUYẾT ĐỊNH Ban hành quy chế làm việc"
        )
        MauVanBan.objects.create(
            ma_mau="MAU-KH-01",
            ten_mau="Kế hoạch kiểm tra chuyên môn học kỳ 2",
            loai_van_ban="Kế hoạch",
            linh_vuc="Giáo dục Trung học",
            noi_dung_html="<p>KẾ HOẠCH Kiểm tra chuyên môn...</p>",
            noi_dung_text="KẾ HOẠCH Kiểm tra chuyên môn"
        )

    def test_classify_intent(self):
        self.assertEqual(ChatbotNLPService.classify_intent("Xin chào bạn trợ lý ảo"), IntentType.CHAO_HOI)
        self.assertEqual(ChatbotNLPService.classify_intent("Cho tôi xem mẫu quyết định thành lập hội đồng"), IntentType.TIM_MAU)
        self.assertEqual(ChatbotNLPService.classify_intent("Căn lề chuẩn theo nghị định 30 như thế nào?"), IntentType.HOI_THE_THUC)
        self.assertEqual(ChatbotNLPService.classify_intent("Quy trình phê duyệt văn bản đi gồm các bước nào?"), IntentType.HOI_QUY_TRINH)
        self.assertEqual(ChatbotNLPService.classify_intent("Cách thức thực hiện chữ ký số"), IntentType.HOI_KY_SO)

    def test_search_templates(self):
        results = ChatbotNLPService.search_templates("quyết định")
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0].loai_van_ban, "Quyết định")

    def test_process_message_with_history(self):
        res = ChatbotNLPService.process_message("Tôi muốn tìm mẫu kế hoạch năm học mới")
        self.assertIn("kế hoạch", res['answer'].lower())
        self.assertEqual(res['intent'], IntentType.TIM_MAU)
        self.assertGreaterEqual(len(res['suggested_templates']), 1)

        # Kiểm tra bản ghi lịch sử chat được lưu trong database
        self.assertEqual(LichSuChat.objects.count(), 1)

    def test_xin_chao_da_nang_not_swallowed_by_greeting(self):
        MauVanBan.objects.create(
            ma_mau="128/KH-UBND",
            ten_mau="Kế hoạch thực hiện Dự án truyền thông “Xin chào Đà Nẵng - Global Greetings to Da Nang”",
            loai_van_ban="Kế hoạch",
            linh_vuc="Hành chính - Đối ngoại",
            noi_dung_html="<p>Xin chào Đà Nẵng</p>",
            noi_dung_text="Dự án truyền thông Xin chào Đà Nẵng Global Greetings to Da Nang"
        )
        res = ChatbotNLPService.process_message("Xin chào Đà Nẵng")
        self.assertNotEqual(res['intent'], IntentType.CHAO_HOI)
        self.assertGreaterEqual(len(res['suggested_templates']), 1)
        self.assertEqual(res['suggested_templates'][0]['ma_mau'], "128/KH-UBND")

    def test_search_repository_by_code(self):
        MauVanBan.objects.create(
            ma_mau="1752/QĐ-SGDĐT",
            ten_mau="Quyết định phê duyệt chỉ tiêu tuyển sinh lớp 10",
            loai_van_ban="Quyết định",
            linh_vuc="Giáo dục Trung học",
            noi_dung_html="<p>1752</p>",
            noi_dung_text="chỉ tiêu tuyển sinh lớp 10 THPT tư thục"
        )
        results = ChatbotNLPService.search_repository("1752")
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]['ma_mau'], "1752/QĐ-SGDĐT")

    def test_chatbot_history_api_persists_per_user_and_deletes(self):
        import json
        from authentication.models import NguoiDung
        from common.constants import VaiTroNguoiDung

        user_a = NguoiDung.objects.create(
            ten_dang_nhap="chat_user_a",
            email="chat_user_a@danang.edu.vn",
            mat_khau_hash="h",
            ho_va_ten="Chuyên viên A",
            vai_tro=VaiTroNguoiDung.CHUYEN_VIEN,
            phong_ban="Phòng GDTrH",
        )
        user_b = NguoiDung.objects.create(
            ten_dang_nhap="chat_user_b",
            email="chat_user_b@danang.edu.vn",
            mat_khau_hash="h",
            ho_va_ten="Chuyên viên B",
            vai_tro=VaiTroNguoiDung.CHUYEN_VIEN,
            phong_ban="Phòng TCCB",
        )

        # User A hỏi tìm mẫu kế hoạch
        session = self.client.session
        session['user_id'] = user_a.pk
        session.save()

        post_res = self.client.post(
            '/api/chatbot',
            data=json.dumps({'message': 'Tôi muốn tìm mẫu kế hoạch kiểm tra chuyên môn'}),
            content_type='application/json',
        )
        self.assertEqual(post_res.status_code, 200)
        self.assertTrue(post_res.json()['thanh_cong'])

        # Mở lại Chatbot: GET /api/chatbot/lich-su phải trả về lịch sử + thẻ mẫu gợi ý cho User A
        hist_a = self.client.get('/api/chatbot/lich-su')
        self.assertEqual(hist_a.status_code, 200)
        payload_a = hist_a.json()
        self.assertEqual(payload_a['tong_so'], 1)
        self.assertEqual(payload_a['du_lieu'][0]['cau_hoi'], 'Tôi muốn tìm mẫu kế hoạch kiểm tra chuyên môn')
        self.assertGreaterEqual(len(payload_a['du_lieu'][0]['mau_de_xuat']), 1)

        # User B không được thấy lịch sử của User A
        session = self.client.session
        session['user_id'] = user_b.pk
        session.save()
        hist_b = self.client.get('/api/chatbot/lich-su').json()
        self.assertEqual(hist_b['tong_so'], 0)

        # User A xóa lịch sử -> không làm ảnh hưởng dữ liệu khác và trả về 0
        session = self.client.session
        session['user_id'] = user_a.pk
        session.save()
        del_res = self.client.delete('/api/chatbot/lich-su')
        self.assertEqual(del_res.status_code, 200)
        self.assertTrue(del_res.json()['thanh_cong'])
        self.assertEqual(self.client.get('/api/chatbot/lich-su').json()['tong_so'], 0)

    def test_search_repository_and_preview_include_ho_so_and_archived_docs(self):
        import json
        import tempfile
        from datetime import date
        from pathlib import Path
        from django.test import override_settings
        from ho_so.models import HoSoLuuTru, VanBanBanHanh

        with tempfile.TemporaryDirectory() as tmp_media:
            media_root = Path(tmp_media)
            pdf_dir = media_root / "van_ban_di"
            pdf_dir.mkdir(parents=True, exist_ok=True)
            (pdf_dir / "doc_1225.pdf").write_bytes(b"%PDF-1.4\n%Mock1225\n")

            with override_settings(MEDIA_ROOT=str(media_root), MEDIA_URL="/media/"):
                hs = HoSoLuuTru.objects.create(
                    ma_ho_so="HS-2026-VP-015",
                    tieu_de="Hồ sơ kiểm tra 1225",
                    don_vi="Văn phòng Sở GD&ĐT",
                    nam_tai_lieu=2026,
                )
                vbbh = VanBanBanHanh.objects.create(
                    so_ky_hieu="1225/SGDĐT-VP",
                    trich_yeu="V/v triển khai thực hiện nhiệm vụ: rà soát",
                    loai_van_ban="Công văn",
                    co_quan_ban_hanh="Văn phòng Sở",
                    nguoi_ky="Lê Thị Bích Thuận",
                    chuc_vu_nguoi_ky="Giám đốc Sở",
                    ngay_ky=date(2026, 12, 1),
                    ngay_ban_hanh=date(2026, 12, 1),
                    ho_so=hs,
                    tep_dinh_kem="/media/van_ban_di/doc_1225.pdf",
                )

                # Tìm theo số ký hiệu 1225
                res_code = self.client.post(
                    '/api/chatbot',
                    data=json.dumps({'message': 'văn bản 1225'}),
                    content_type='application/json',
                )
                self.assertEqual(res_code.status_code, 200)
                cards = res_code.json()['mau_de_xuat']
                self.assertTrue(any(c['loai_tep'] == 'van_ban_ban_hanh' and c['ma_mau'] == '1225/SGDĐT-VP' for c in cards))

                # Tìm theo mã hồ sơ HS-2026-VP-015 hoặc tên không dấu "ra soat" phải ra cả hồ sơ lẫn văn bản bên trong
                res_hs = self.client.get('/api/chatbot/hoi-dap?q=h%E1%BB%93%20s%C6%A1%20HS-2026-VP-015')
                self.assertEqual(res_hs.status_code, 200)
                hs_cards = res_hs.json()['danh_sach_mau']
                self.assertTrue(any(c['loai_tep'] == 'ho_so' and c['ma_mau'] == 'HS-2026-VP-015' for c in hs_cards))
                self.assertTrue(any(c['loai_tep'] == 'van_ban_ban_hanh' and c['ma_mau'] == '1225/SGDĐT-VP' for c in hs_cards))

                res_no_accent = self.client.get('/api/chatbot/hoi-dap?q=ra%20soat')
                self.assertTrue(any(c['ma_mau'] == '1225/SGDĐT-VP' for c in res_no_accent.json()['danh_sach_mau']))

                # Xem trước văn bản lưu trong hồ sơ & xem trước mục lục hồ sơ
                prev_doc = self.client.get(f'/api/chatbot/xem-truoc/van_ban_ban_hanh/{vbbh.van_ban_id}')
                self.assertEqual(prev_doc.status_code, 200)
                self.assertIn('/media/van_ban_di/doc_1225.pdf', prev_doc.json()['noi_dung_html'])

                prev_hs = self.client.get(f'/api/chatbot/xem-truoc/ho_so/{hs.ho_so_id}')
                self.assertEqual(prev_hs.status_code, 200)
                self.assertIn('1225/SGDĐT-VP', prev_hs.json()['noi_dung_html'])
