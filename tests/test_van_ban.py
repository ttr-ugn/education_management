"""
Education Management - Unit Tests for Document Workflow Service (Van Ban)
Kiểm tra chu trình luân chuyển văn bản đi và vào sổ văn bản đến theo Nghị định 30/2020/NĐ-CP.
"""

from datetime import date
from django.test import TestCase

from authentication.models import NguoiDung
from van_ban.models import VanBanDi, VanBanDen, LichSuXuLyVanBan
from van_ban.services import (
    DocumentNumberingService,
    OutboundDocumentService,
    InboundDocumentService,
)
from common.constants import (
    VaiTroNguoiDung,
    TrangThaiVanBanDi,
    TrangThaiVanBanDen,
)


class VanBanWorkflowTestCase(TestCase):
    """Kiểm tra toàn bộ luồng xử lý văn bản đi"""

    def setUp(self):
        # Tạo Chuyên viên
        self.chuyen_vien = NguoiDung.objects.create(
            ten_dang_nhap="chuyenvien_vb",
            ho_va_ten="Nguyễn Văn Nam",
            email="nam.nv@danang.edu.vn",
            vai_tro=VaiTroNguoiDung.CHUYEN_VIEN,
            phong_ban="Phòng Giáo dục Trung học"
        )
        self.chuyen_vien.set_password("Pass@123456")
        self.chuyen_vien.save()

        # Tạo Văn thư
        self.van_thu = NguoiDung.objects.create(
            ten_dang_nhap="vanthu_vb",
            ho_va_ten="Nguyễn Thị Thu Hằng",
            email="hang.ntt@danang.edu.vn",
            vai_tro=VaiTroNguoiDung.VAN_THU,
            phong_ban="Văn phòng Sở"
        )
        self.van_thu.set_password("Pass@123456")
        self.van_thu.save()

        # Tạo Lãnh đạo
        self.lanh_dao = NguoiDung.objects.create(
            ten_dang_nhap="lanhdao_vb",
            ho_va_ten="Mai Tấn Linh",
            email="linh.mt@danang.edu.vn",
            vai_tro=VaiTroNguoiDung.LANH_DAO,
            chuc_vu="Phó Giám đốc Sở",
            phong_ban="Ban Giám đốc Sở"
        )
        self.lanh_dao.set_password("Pass@123456")
        self.lanh_dao.save()

    def test_document_numbering_generator(self):
        so_qd = DocumentNumberingService.generate_next_outbound_number("Quyết định", 2026)
        self.assertIn("/QĐ-SGDĐT", so_qd)

        so_kh = DocumentNumberingService.generate_next_outbound_number("Kế hoạch", 2026)
        self.assertIn("/KH-SGDĐT", so_kh)

    def test_complete_outbound_workflow(self):
        # 1. Chuyên viên soạn dự thảo
        doc = OutboundDocumentService.create_draft(
            author=self.chuyen_vien,
            trich_yeu="Về việc phân luồng tuyển sinh vào lớp 10 năm học 2026 - 2027",
            loai_van_ban="Kế hoạch",
            do_khan="Bình thường",
            noi_nhan="Các trường THPT trên địa bàn TP",
            lanh_dao_ky=self.lanh_dao
        )
        self.assertEqual(doc.trang_thai, TrangThaiVanBanDi.DU_THAO)
        self.assertEqual(doc.lich_su.count(), 1)

        # 2. Chuyên viên trình văn thư kiểm tra
        success, _ = OutboundDocumentService.submit_to_clerk(doc.van_ban_id, self.chuyen_vien, "Kính trình văn thư soát thể thức")
        self.assertTrue(success)
        doc.refresh_from_db()
        self.assertEqual(doc.trang_thai, TrangThaiVanBanDi.CHO_VAN_THU_KIEM_TRA)

        # 3. Văn thư kiểm tra duyệt đạt yêu cầu
        success, _ = OutboundDocumentService.clerk_review(doc.van_ban_id, self.van_thu, approved=True, y_kien="Thể thức chuẩn Nghị định 30")
        self.assertTrue(success)
        doc.refresh_from_db()
        self.assertEqual(doc.trang_thai, TrangThaiVanBanDi.CHO_LANH_DAO_DUYET)

        # 4. Lãnh đạo ký số phê duyệt
        success, _, sig_data = OutboundDocumentService.leader_sign_and_approve(
            doc.van_ban_id, self.lanh_dao, approved=True, y_kien="Đồng ý ban hành", x=420, y=680
        )
        self.assertTrue(success)
        self.assertIsNotNone(sig_data)
        doc.refresh_from_db()
        self.assertEqual(doc.trang_thai, TrangThaiVanBanDi.CHO_CAP_SO)
        self.assertIsNotNone(doc.file_da_ky_ten)

        # 5. Văn thư cấp số và ban hành
        success, _, so_ban_hanh = OutboundDocumentService.issue_document(
            doc.van_ban_id, self.van_thu, so_ky_hieu="88/KH-SGDĐT", ngay_ban_hanh=date(2026, 3, 15)
        )
        self.assertTrue(success)
        doc.refresh_from_db()
        self.assertEqual(doc.trang_thai, TrangThaiVanBanDi.DA_BAN_HANH)
        self.assertEqual(doc.so_ky_hieu, "88/KH-SGDĐT")

        # Kiểm tra nhật ký lịch sử luân chuyển
        history = doc.lich_su.all()
        self.assertEqual(history.count(), 5)

    def test_inbound_document_registration_and_assignment(self):
        doc = InboundDocumentService.register_inbound_document(
            clerk=self.van_thu,
            so_ky_hieu="450/BGDĐT-GDTrH",
            co_quan_ban_hanh="Bộ Giáo dục và Đào tạo",
            trich_yeu="Hướng dẫn triển khai đề án giáo dục thông minh giai đoạn 2026-2030",
            loai_van_ban="Hướng dẫn",
            do_khan="Khẩn",
            han_xu_ly=date(2026, 4, 30)
        )
        self.assertIsNotNone(doc.so_den)
        self.assertEqual(doc.trang_thai, TrangThaiVanBanDen.CHO_TIEP_NHAN)

        # Lãnh đạo chỉ đạo và phân công chuyên viên
        ok, msg = InboundDocumentService.assign_directive(
            van_ban_id=doc.van_ban_id,
            leader=self.lanh_dao,
            assignee=self.chuyen_vien,
            directive_text="Giao phòng GDTrH tham mưu kế hoạch chi tiết trước ngày 25/04."
        )
        self.assertTrue(ok)
        doc.refresh_from_db()
        self.assertEqual(doc.trang_thai, TrangThaiVanBanDen.DANG_XU_LY)
        self.assertEqual(doc.nguoi_chu_tri, self.chuyen_vien)

    def test_chung_thuc_chu_ky_so_page_and_api(self):
        """Kiểm tra trang và API Dịch vụ chứng thực chữ ký số."""
        # 1. Kiểm tra tải giao diện chứng thực
        response = self.client.get('/pages/van-ban-di/chung-thuc-chu-ky-so.html')
        self.assertEqual(response.status_code, 200)

        # 2. Tạo một văn bản đã ký số
        doc = VanBanDi.objects.create(
            trich_yeu="Kế hoạch tuyển sinh đầu cấp năm học 2026-2027",
            loai_van_ban="Kế hoạch",
            nguoi_soan=self.chuyen_vien,
            lanh_dao_ky=self.lanh_dao,
            lanh_dao_ky_ten="Mai Tấn Linh",
            trang_thai="DA_KY_CHO_BAN_HANH"
        )

        # 3. Kiểm tra API GET danh sách văn bản và CA
        res_get = self.client.get('/api/van-ban-di/chung-thuc-chu-ky-so')
        self.assertEqual(res_get.status_code, 200)
        data_get = res_get.json()
        self.assertTrue(data_get['thanh_cong'])
        self.assertIn('chung_thu_ca', data_get)
        self.assertIn('danh_sach_van_ban', data_get)
        self.assertGreaterEqual(len(data_get['danh_sach_van_ban']), 1)

        # 4. Kiểm tra API POST thẩm định theo ID văn bản
        res_post_id = self.client.post('/api/van-ban-di/chung-thuc-chu-ky-so', {'van_ban_id': doc.van_ban_id})
        self.assertEqual(res_post_id.status_code, 200)
        data_post_id = res_post_id.json()
        self.assertTrue(data_post_id['thanh_cong'])
        self.assertTrue(data_post_id['hop_le'])
        self.assertEqual(data_post_id['ket_qua']['trang_thai'], 'TOAN_VEN_HOP_LE')
        self.assertIsNotNone(data_post_id['ket_qua']['ma_bam_sha256'])

        # 5. Kiểm tra API POST thẩm định với tệp tải lên
        from django.core.files.uploadedfile import SimpleUploadedFile
        test_file = SimpleUploadedFile("quyet_dinh_signed.pdf", b"%PDF-1.4 Mock signed content with VGCA certificate", content_type="application/pdf")
        res_post_file = self.client.post('/api/van-ban-di/chung-thuc-chu-ky-so', {'file': test_file})
        self.assertEqual(res_post_file.status_code, 200)
        data_post_file = res_post_file.json()
        self.assertTrue(data_post_file['thanh_cong'])
        self.assertTrue(data_post_file['hop_le'])
        self.assertIn('ma_bam_sha256', data_post_file['ket_qua'])

    def test_api_ky_so_phe_duyet(self):
        """Kiểm tra API Ký số văn bản của Lãnh đạo."""
        doc = VanBanDi.objects.create(
            trich_yeu="Quyết định khen thưởng tập thể cán bộ giáo viên",
            loai_van_ban="Quyết định",
            nguoi_soan=self.chuyen_vien,
            trang_thai="CHO_LANH_DAO_KY"
        )
        res = self.client.post(f'/api/van-ban-di/{doc.van_ban_id}/ky-so')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['thanh_cong'])
        doc.refresh_from_db()
        self.assertEqual(doc.trang_thai, 'DA_KY_CHO_BAN_HANH')
        self.assertIsNotNone(doc.thoi_gian_ky)
        self.assertIsNotNone(doc.lanh_dao_ky_ten)

    def test_upload_van_ban_di_and_van_ban_den_files_saved_and_downloadable(self):
        """Kiểm tra upload tệp đính kèm thật cho Văn bản đi và Văn bản đến được lưu vào hệ thống và tải lại đúng nội dung."""
        import tempfile
        from pathlib import Path
        from django.test import override_settings
        from django.core.files.uploadedfile import SimpleUploadedFile
        from van_ban.models import VanBanDen
        from thong_bao.models import ThongBao

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=Path(tmp_media), MEDIA_URL='/media/'):
                session = self.client.session
                session['user_id'] = self.chuyen_vien.pk
                session.save()

                pdf_bytes = b"%PDF-1.4\n%Upload test VanBanDi content\n"
                uploaded_vbd = SimpleUploadedFile("DuThao_ThuNghiem.pdf", pdf_bytes, content_type="application/pdf")
                res_di = self.client.post(
                    '/api/van-ban-di',
                    {
                        'trich_yeu': 'Dự thảo kiểm tra upload tệp PDF',
                        'loai_van_ban': 'Công văn',
                        'don_vi_soan_thao': 'Phòng GD Trung học',
                        'noi_nhan': 'Ban Giám đốc Sở',
                        'tep_dinh_kem': uploaded_vbd,
                    },
                )
                self.assertEqual(res_di.status_code, 200)
                payload_di = res_di.json()
                self.assertTrue(payload_di['thanh_cong'])
                doc_id = payload_di['van_ban_id']

                vb_di = VanBanDi.objects.get(pk=doc_id)
                self.assertEqual(vb_di.file_goc_ten, "DuThao_ThuNghiem.pdf")
                self.assertTrue(vb_di.file_goc_path.startswith('/media/van_ban_di/'))
                saved_files_di = list((Path(tmp_media) / 'van_ban_di').iterdir())
                self.assertEqual(len(saved_files_di), 1)
                self.assertEqual(saved_files_di[0].read_bytes(), pdf_bytes)

                # Tải về và xem trước trả đúng nội dung file đã upload
                dl_di = self.client.get(f'/api/van-ban-di/{doc_id}/download?type=goc')
                self.assertEqual(dl_di.status_code, 200)
                try:
                    self.assertEqual(b"".join(dl_di.streaming_content), pdf_bytes)
                finally:
                    dl_di.close()

                preview_di = self.client.get(f'/api/van-ban-di/{doc_id}/preview')
                self.assertEqual(preview_di.status_code, 200)
                self.assertEqual(preview_di['Content-Type'], 'application/pdf')
                preview_di.close()

                # Kiểm tra upload tệp DOCX trích xuất đúng nội dung thật khi xem trước
                import io, zipfile
                docx_buf = io.BytesIO()
                with zipfile.ZipFile(docx_buf, 'w') as zf:
                    zf.writestr(
                        'word/document.xml',
                        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        '<w:body><w:p><w:r><w:t>Noi dung that trong file DOCX upload</w:t></w:r></w:p></w:body>'
                        '</w:document>',
                    )
                uploaded_docx = SimpleUploadedFile(
                    "KeHoach_That.docx",
                    docx_buf.getvalue(),
                    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
                res_docx = self.client.post(
                    '/api/van-ban-di',
                    {'trich_yeu': 'Dự thảo DOCX thật', 'loai_van_ban': 'Kế hoạch', 'tep_dinh_kem': uploaded_docx},
                )
                self.assertEqual(res_docx.status_code, 200)
                docx_id = res_docx.json()['van_ban_id']
                prev_docx = self.client.get(f'/api/van-ban-di/{docx_id}/preview')
                self.assertEqual(prev_docx.status_code, 200)
                self.assertIn('Noi dung that trong file DOCX upload', prev_docx.content.decode('utf-8'))

                # Kiểm tra chỉ Văn thư và người soạn nhận thông báo trình dự thảo (không phát toàn cơ quan)
                self.assertFalse(ThongBao.objects.filter(tieu_de__icontains='Dự thảo văn bản mới', nguoi_nhan__isnull=True).exists())

                # Upload văn bản đến
                vbd_den_bytes = b"%PDF-1.4\n%Upload test VanBanDen content\n"
                uploaded_den = SimpleUploadedFile("CongVan_Den_2026.pdf", vbd_den_bytes, content_type="application/pdf")
                res_den = self.client.post(
                    '/api/van-ban-den',
                    {
                        'so_ky_hieu': '999/BGDĐT-VP',
                        'co_quan_ban_hanh': 'Bộ GD&ĐT',
                        'trich_yeu': 'Văn bản đến test lưu tệp thật',
                        'loai_van_ban': 'Công văn',
                        'tep_dinh_kem': uploaded_den,
                    },
                )
                self.assertEqual(res_den.status_code, 200)
                den_id = res_den.json()['van_ban_id']
                vb_den = VanBanDen.objects.get(pk=den_id)
                self.assertEqual(vb_den.tep_dinh_kem_ten, 'CongVan_Den_2026.pdf')
                self.assertTrue(vb_den.tep_dinh_kem_path.startswith('/media/van_ban_den/'))

                dl_den = self.client.get(f'/api/van-ban-den/{den_id}/download')
                self.assertEqual(dl_den.status_code, 200)
                try:
                    self.assertEqual(b"".join(dl_den.streaming_content), vbd_den_bytes)
                finally:
                    dl_den.close()

    def test_api_ban_hanh_updates_status_links_ho_so_and_modal_balanced(self):
        """Kiểm tra HTML modal ban-hanh cân bằng và API cấp số/ban hành đồng bộ hồ sơ lưu trữ."""
        import json
        from html.parser import HTMLParser
        from ho_so.models import HoSoLuuTru, VanBanBanHanh

        html = self.client.get('/pages/van-ban-di/ban-hanh.html').content.decode('utf-8')

        class ModalParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.ancestors = {}

            def handle_starttag(self, tag, attrs):
                attr_dict = dict(attrs)
                if attr_dict.get('id') in ('publishModal', 'modalTrichYeu', 'modalSoKyHieu', 'btnConfirmPublish'):
                    self.ancestors[attr_dict['id']] = list(self.stack)
                if tag in ('div', 'button', 'select'):
                    self.stack.append((tag, attr_dict.get('id', '')))

            def handle_endtag(self, tag):
                if tag in ('div', 'button', 'select'):
                    for i in range(len(self.stack) - 1, -1, -1):
                        if self.stack[i][0] == tag:
                            self.stack.pop(i)
                            break

        parser = ModalParser()
        parser.feed(html)
        self.assertEqual(parser.stack, [])
        self.assertNotIn(('div', 'modalTrichYeu'), parser.ancestors['modalSoKyHieu'])
        self.assertNotIn(('div', 'modalTrichYeu'), parser.ancestors['btnConfirmPublish'])

        hs = HoSoLuuTru.objects.create(
            ma_ho_so="HS-2026-TEST",
            tieu_de="Hồ sơ kiểm tra ban hành",
            don_vi="Văn phòng Sở",
            nguoi_lap=self.van_thu,
        )
        doc = VanBanDi.objects.create(
            trich_yeu="Văn bản chờ Văn thư cấp số ban hành",
            loai_van_ban="Công văn",
            nguoi_soan=self.chuyen_vien,
            lanh_dao_ky=self.lanh_dao,
            lanh_dao_ky_ten=self.lanh_dao.ho_va_ten,
            trang_thai="DA_KY_CHO_BAN_HANH",
        )

        session = self.client.session
        session['user_id'] = self.van_thu.pk
        session.save()

        res = self.client.post(
            f'/api/van-ban-di/{doc.van_ban_id}/ban-hanh',
            data=json.dumps({
                'so_ky_hieu': '1250/SGDĐT-VP',
                'ngay_ban_hanh': '2026-12-01',
                'ho_so_id': hs.ho_so_id,
            }),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()['thanh_cong'])

        doc.refresh_from_db()
        hs.refresh_from_db()
        self.assertEqual(doc.trang_thai, 'DA_BAN_HANH')
        self.assertEqual(doc.so_ky_hieu, '1250/SGDĐT-VP')
        self.assertEqual(hs.so_luong_van_ban, 1)
        self.assertTrue(VanBanBanHanh.objects.filter(so_ky_hieu='1250/SGDĐT-VP', ho_so=hs).exists())

    def test_uploaded_docx_and_doc_preview_show_real_file_without_fake_boilerplate(self):
        """Tệp DOCX/DOC thật phải hiển thị đúng nội dung hoặc thẻ tải tệp, không chèn văn bản mẫu giả."""
        import io
        import tempfile
        import zipfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                session = self.client.session
                session['user_id'] = self.chuyen_vien.pk
                session.save()

                docx_buf = io.BytesIO()
                with zipfile.ZipFile(docx_buf, 'w') as zf:
                    zf.writestr(
                        'word/document.xml',
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        '<w:body><w:p><w:r><w:t>Noi dung that tu chuyen vien 2026</w:t></w:r></w:p></w:body>'
                        '</w:document>',
                    )
                res_docx = self.client.post('/api/van-ban-di', {
                    'trich_yeu': 'Kế hoạch kiểm tra chuyên môn thật',
                    'loai_van_ban': 'Kế hoạch',
                    'noi_nhan': 'Các trường THPT',
                    'tep_dinh_kem': SimpleUploadedFile(
                        'ke_hoach_that.docx',
                        docx_buf.getvalue(),
                        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    ),
                })
                self.assertEqual(res_docx.status_code, 200)
                docx_id = res_docx.json()['van_ban_id']
                prev_docx = self.client.get(f'/api/van-ban-di/{docx_id}/preview?type=goc')
                self.assertEqual(prev_docx.status_code, 200)
                body_docx = prev_docx.content.decode('utf-8')
                self.assertIn('Noi dung that tu chuyen vien 2026', body_docx)
                self.assertIn('ke_hoach_that.docx', body_docx)
                self.assertNotIn('Thực hiện chức năng, nhiệm vụ quản lý nhà nước', body_docx)
                self.assertNotIn('ỦY BAN NHÂN DÂN THÀNH PHỐ ĐÀ NẴNG', body_docx)

                res_doc = self.client.post('/api/van-ban-di', {
                    'trich_yeu': 'Tờ trình định dạng DOC nhị phân',
                    'loai_van_ban': 'Tờ trình',
                    'noi_nhan': 'Ban Giám đốc Sở',
                    'tep_dinh_kem': SimpleUploadedFile(
                        'to_trinh_that.doc',
                        b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1FAKE_BINARY_DOC',
                        content_type='application/msword',
                    ),
                })
                self.assertEqual(res_doc.status_code, 200)
                doc_id = res_doc.json()['van_ban_id']
                prev_doc = self.client.get(f'/api/van-ban-di/{doc_id}/preview?type=goc')
                self.assertEqual(prev_doc.status_code, 200)
                body_doc = prev_doc.content.decode('utf-8')
                self.assertIn('to_trinh_that.doc', body_doc)
                self.assertIn(f'/api/van-ban-di/{doc_id}/download?type=goc', body_doc)
                self.assertNotIn('Thực hiện chức năng, nhiệm vụ quản lý nhà nước', body_doc)

    def test_return_draft_links_to_task_and_resubmit_workflow(self):
        """Văn thư trả lại văn bản phải hiện ở Công việc của Chuyên viên và hỗ trợ sửa, gửi lại."""
        import json
        import tempfile
        from datetime import timedelta
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from cong_viec.models import CongViec
        from thong_bao.models import ThongBao

        task = CongViec.objects.create(
            ten_cong_viec="Soạn hướng dẫn thi học sinh giỏi",
            noi_dung="Dự thảo văn bản trình Văn thư kiểm tra",
            nguoi_giao=self.lanh_dao,
            nguoi_xu_ly=self.chuyen_vien,
            phong_ban=self.chuyen_vien.phong_ban,
            han_hoan_thanh=date.today() + timedelta(days=5),
            tien_do=0,
            trang_thai='CHUA_THUC_HIEN',
        )

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                session = self.client.session
                session['user_id'] = self.chuyen_vien.pk
                session.save()

                res_create = self.client.post('/api/van-ban-di', {
                    'trich_yeu': 'Dự thảo lần 1 cho nhiệm vụ HSG',
                    'loai_van_ban': 'Công văn',
                    'lanh_dao_ky': f'{self.lanh_dao.ho_va_ten} (Giám đốc Sở)',
                    'don_vi_soan_thao': self.chuyen_vien.phong_ban,
                    'noi_nhan': 'Các trường THPT',
                    'cong_viec_id': str(task.cong_viec_id),
                    'tep_dinh_kem': SimpleUploadedFile('duthao_v1.txt', b'Noi dung phien ban 1', content_type='text/plain'),
                })
                self.assertEqual(res_create.status_code, 200)
                vb_id = res_create.json()['van_ban_id']

                vb = VanBanDi.objects.get(pk=vb_id)
                task.refresh_from_db()
                self.assertEqual(vb.cong_viec_id, task.cong_viec_id)
                self.assertEqual(vb.lanh_dao_ky_id, self.lanh_dao.pk)
                self.assertEqual(task.trang_thai, 'DANG_THUC_HIEN')
                self.assertEqual(task.tien_do, 50)

                # Văn thư trả lại dự thảo
                session['user_id'] = self.van_thu.pk
                session.save()
                res_return = self.client.post(
                    f'/api/van-ban-di/{vb_id}/van-thu-tra-lai',
                    data=json.dumps({'ly_do': 'Sai thể thức căn lề và tên tệp'}),
                    content_type='application/json',
                )
                self.assertEqual(res_return.status_code, 200)
                vb.refresh_from_db()
                self.assertEqual(vb.trang_thai, 'VAN_THU_TRA_LAI')
                self.assertEqual(vb.y_kien_van_thu, 'Sai thể thức căn lề và tên tệp')

                self.assertTrue(
                    ThongBao.objects.filter(
                        nguoi_nhan=self.chuyen_vien,
                        lien_ket=f'/pages/van-ban-di/soan-thao.html?id={vb_id}',
                    ).exists()
                )

                # API Công việc của Chuyên viên phải hiển thị văn bản bị trả lại
                session['user_id'] = self.chuyen_vien.pk
                session.save()
                cv_list = self.client.get('/api/cong-viec').json()['du_lieu']
                matched_task = next(item for item in cv_list if item['id'] == task.cong_viec_id)
                self.assertEqual(len(matched_task['van_ban_tra_lai']), 1)
                self.assertEqual(matched_task['van_ban_tra_lai'][0]['id'], vb_id)
                self.assertEqual(matched_task['van_ban_tra_lai'][0]['ly_do_chinh_sua'], 'Sai thể thức căn lề và tên tệp')

                # Chuyên viên mở trang soạn thảo ?id=... và gửi lại tệp mới
                res_resubmit = self.client.post(f'/api/van-ban-di/{vb_id}', {
                    'trich_yeu': 'Dự thảo lần 2 đã sửa thể thức',
                    'loai_van_ban': 'Công văn',
                    'noi_nhan': 'Các trường THPT',
                    'cong_viec_id': str(task.cong_viec_id),
                    'resubmit': '1',
                    'tep_dinh_kem': SimpleUploadedFile('duthao_v2.txt', b'Noi dung phien ban 2 chuan', content_type='text/plain'),
                })
                self.assertEqual(res_resubmit.status_code, 200)
                vb.refresh_from_db()
                self.assertEqual(vb.trang_thai, 'CHO_VAN_THU_KIEM_TRA')
                self.assertEqual(vb.y_kien_van_thu, '')
                self.assertIn('duthao_v2', vb.file_goc_ten)

                prev_v2 = self.client.get(f'/api/van-ban-di/{vb_id}/preview?type=goc').content.decode('utf-8')
                self.assertIn('Noi dung phien ban 2 chuan', prev_v2)

                cv_after = self.client.get('/api/cong-viec').json()['du_lieu']
                matched_after = next(item for item in cv_after if item['id'] == task.cong_viec_id)
                self.assertEqual(matched_after['van_ban_tra_lai'], [])
                self.assertTrue(
                    ThongBao.objects.filter(
                        nguoi_nhan=self.van_thu,
                        tieu_de__icontains='Dự thảo chỉnh sửa gửi lại',
                        lien_ket=f'/pages/van-ban-di/kiem-tra.html?id={vb_id}',
                    ).exists()
                )

                # Văn thư trình Lãnh đạo (75%) -> Lãnh đạo ký số (90%) -> Ban hành (100% HOAN_THANH)
                session['user_id'] = self.van_thu.pk
                session.save()
                self.assertEqual(self.client.post(f'/api/van-ban-di/{vb_id}/trinh-lanh-dao', data=json.dumps({'ghi_chu': 'Đạt'}), content_type='application/json').status_code, 200)
                task.refresh_from_db()
                self.assertEqual(task.tien_do, 75)

                session['user_id'] = self.lanh_dao.pk
                session.save()
                self.assertEqual(self.client.post(f'/api/van-ban-di/{vb_id}/ky-so').status_code, 200)
                task.refresh_from_db()
                self.assertEqual(task.tien_do, 90)

                session['user_id'] = self.van_thu.pk
                session.save()
                self.assertEqual(
                    self.client.post(
                        f'/api/van-ban-di/{vb_id}/ban-hanh',
                        data=json.dumps({'so_ky_hieu': '1400/SGDĐT-VP', 'ngay_ban_hanh': '2026-12-01'}),
                        content_type='application/json',
                    ).status_code,
                    200,
                )
                task.refresh_from_db()
                self.assertEqual(task.tien_do, 100)
                self.assertEqual(task.trang_thai, 'HOAN_THANH')

    def test_ban_hanh_auto_archives_without_ho_so_id_and_handles_duplicate_number(self):
        """Ban hành không chọn ho_so_id vẫn tự động lưu vào Hồ sơ tài liệu và không rớt bản ghi khi trùng số."""
        import json
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from ho_so.models import HoSoLuuTru, VanBanBanHanh

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media, MEDIA_URL='/media/'):
                session = self.client.session
                session['user_id'] = self.van_thu.pk
                session.save()

                from pathlib import Path
                van_ban_dir = Path(tmp_media) / 'van_ban_di'
                van_ban_dir.mkdir(parents=True, exist_ok=True)
                (van_ban_dir / 'real_a.pdf').write_bytes(b'%PDF-1.4\n%RealA\n')
                (van_ban_dir / 'goc_b.pdf').write_bytes(b'%PDF-1.4\n%RealB\n')

                d1 = VanBanDi.objects.create(
                    trich_yeu="Văn bản 1 ban hành tự động vào hồ sơ",
                    loai_van_ban="Công văn",
                    don_vi_soan_thao="Văn phòng Sở",
                    nguoi_soan=self.chuyen_vien,
                    lanh_dao_ky=self.lanh_dao,
                    lanh_dao_ky_ten=self.lanh_dao.ho_va_ten,
                    y_kien_van_thu="Văn thư đã kiểm tra thể thức văn bản đạt yêu cầu.",
                    trang_thai="DA_KY_CHO_BAN_HANH",
                    file_goc_path="/media/van_ban_di/real_a.pdf",
                    file_goc_ten="real_a.pdf",
                    file_da_ky_path="/uploads/signed/signed_virtual_a.pdf",
                    file_da_ky_ten="signed_virtual_a.pdf",
                )
                d2 = VanBanDi.objects.create(
                    trich_yeu="Văn bản 2 ban hành cùng số vẫn lưu vào hồ sơ",
                    loai_van_ban="Công văn",
                    don_vi_soan_thao="Văn phòng Sở",
                    nguoi_soan=self.chuyen_vien,
                    lanh_dao_ky=self.lanh_dao,
                    lanh_dao_ky_ten=self.lanh_dao.ho_va_ten,
                    trang_thai="DA_KY_CHO_BAN_HANH",
                    file_goc_path="/media/van_ban_di/goc_b.pdf",
                    file_goc_ten="goc_b.pdf",
                )

                # Xuất bản d1 mà KHÔNG truyền ho_so_id
                r1 = self.client.post(
                    f'/api/van-ban-di/{d1.van_ban_id}/ban-hanh',
                    data=json.dumps({'so_ky_hieu': '1225/SGDĐT-VP', 'ngay_ban_hanh': '2026-12-01'}),
                    content_type='application/json',
                )
                self.assertEqual(r1.status_code, 200)
                p1 = r1.json()
                self.assertTrue(p1['thanh_cong'])
                self.assertIsNotNone(p1['ho_so'])
                # Văn bản đã ban hành không hiển thị nhãn lỗi ly_do_chinh_sua từ ghi chú duyệt thể thức
                self.assertEqual(p1['du_lieu']['ly_do_chinh_sua'], '')

                hs_id = p1['ho_so']['ho_so_id']
                # Xuất bản d2 cùng số 1225/SGDĐT-VP cũng không truyền ho_so_id
                r2 = self.client.post(
                    f'/api/van-ban-di/{d2.van_ban_id}/ban-hanh',
                    data=json.dumps({'so_ky_hieu': '1225/SGDĐT-VP', 'ngay_ban_hanh': '2026-12-01'}),
                    content_type='application/json',
                )
                self.assertEqual(r2.status_code, 200)
                p2 = r2.json()
                self.assertEqual(p2['ho_so']['ho_so_id'], hs_id)

                hs = HoSoLuuTru.objects.get(pk=hs_id)
                self.assertEqual(hs.so_luong_van_ban, 2)
                self.assertEqual(VanBanBanHanh.objects.filter(ho_so=hs).count(), 2)
                archived_1 = VanBanBanHanh.objects.get(van_ban_di=d1)
                self.assertTrue(archived_1.tep_dinh_kem.startswith('/media/van_ban_di/signed_'))
                self.assertTrue(VanBanBanHanh.objects.filter(van_ban_di=d2).exists())

                hs_docs = self.client.get(f'/api/ho-so/{hs_id}/van-ban').json()['du_lieu']
                self.assertEqual(len(hs_docs), 2)
                self.assertTrue(any(item['nguon'] == 'PDF gốc lưu trữ' for item in hs_docs))

                next_res = self.client.get('/api/van-ban-di/next-number?loai=Kế hoạch')
                self.assertEqual(next_res.status_code, 200)
                self.assertTrue(next_res.json()['so_ky_hieu'].endswith('/SGDĐT-KH'))

    def test_ky_so_and_ban_hanh_stamp_real_pdf_with_digital_signature_and_red_seal(self):
        """Ký số và ban hành phải đóng trực tiếp khung Chữ ký số và Dấu mộc đỏ vào PDF thật."""
        import io
        import json
        import tempfile
        from pathlib import Path
        from pypdf import PdfReader
        from reportlab.pdfgen import canvas
        from reportlab.lib.pagesizes import A4
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings

        # Tạo file PDF 2 trang hợp lệ làm file gốc Chuyên viên tải lên
        pdf_buf = io.BytesIO()
        c = canvas.Canvas(pdf_buf, pagesize=A4)
        c.drawString(72, 750, "Trang 1 noi dung du thao goc")
        c.showPage()
        c.drawString(72, 750, "Trang 2 noi dung ket thuc")
        c.save()

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=Path(tmp_media), MEDIA_URL='/media/'):
                session = self.client.session
                session['user_id'] = self.chuyen_vien.pk
                session.save()

                res_create = self.client.post('/api/van-ban-di', {
                    'trich_yeu': 'Kiểm tra đóng dấu mộc đỏ và chữ ký số PDF',
                    'loai_van_ban': 'Công văn',
                    'don_vi_soan_thao': 'Văn phòng Sở',
                    'noi_nhan': 'Các đơn vị trực thuộc',
                    'tep_dinh_kem': SimpleUploadedFile(
                        'du_thao_2_trang.pdf',
                        pdf_buf.getvalue(),
                        content_type='application/pdf',
                    ),
                })
                self.assertEqual(res_create.status_code, 200)
                vb_id = res_create.json()['van_ban_id']

                # Lãnh đạo ký số -> PDF thật có khung chữ ký số
                session['user_id'] = self.lanh_dao.pk
                session.save()
                res_sign = self.client.post(f'/api/van-ban-di/{vb_id}/ky-so')
                self.assertEqual(res_sign.status_code, 200)
                vb = VanBanDi.objects.get(pk=vb_id)
                self.assertTrue(vb.file_da_ky_path.startswith('/media/van_ban_di/signed_'))

                # Văn thư cấp số & ban hành -> PDF thật có cả chữ ký số + dấu mộc đỏ ở trang 1 và trang cuối
                session['user_id'] = self.van_thu.pk
                session.save()
                res_pub = self.client.post(
                    f'/api/van-ban-di/{vb_id}/ban-hanh',
                    data=json.dumps({'so_ky_hieu': '1360/SGDĐT-VP', 'ngay_ban_hanh': '2026-12-01'}),
                    content_type='application/json',
                )
                self.assertEqual(res_pub.status_code, 200)
                vb.refresh_from_db()

                dl_res = self.client.get(f'/api/van-ban-di/{vb_id}/download?type=da_ky')
                self.assertEqual(dl_res.status_code, 200)
                signed_bytes = b''.join(dl_res.streaming_content)
                dl_res.close()

                reader = PdfReader(io.BytesIO(signed_bytes))
                self.assertEqual(len(reader.pages), 2)
                for page_idx in (0, 1):
                    text = reader.pages[page_idx].extract_text()
                    self.assertIn('KÝ SỐ BỞI', text)
                    self.assertIn('SỞ GD&ĐT', text)
                    self.assertIn('ĐÃ BAN HÀNH', text)
                    self.assertIn('1360/SGDĐT-VP', text)

                prev_res = self.client.get(f'/api/van-ban-di/{vb_id}/preview?type=da_ky')
                self.assertEqual(prev_res.status_code, 200)
                self.assertEqual(prev_res['Content-Type'], 'application/pdf')
                prev_res.close()

                # Kiểm tra bản HTML fallback cho văn bản không có file PDF đĩa vẫn có dấu mộc đỏ + chữ ký số
                html_doc = VanBanDi.objects.create(
                    so_ky_hieu='1361/SGDĐT-VP',
                    trich_yeu='Văn bản kiểm tra dấu mộc đỏ bản HTML',
                    loai_van_ban='Công văn',
                    don_vi_soan_thao='Văn phòng Sở',
                    nguoi_soan=self.chuyen_vien,
                    lanh_dao_ky=self.lanh_dao,
                    lanh_dao_ky_ten=self.lanh_dao.ho_va_ten,
                    trang_thai='DA_BAN_HANH',
                )
                prev_html = self.client.get(f'/api/van-ban-di/{html_doc.van_ban_id}/preview').content.decode('utf-8')
                self.assertIn('KÝ SỐ BỞI: SỞ GIÁO DỤC VÀ ĐÀO TẠO', prev_html)
                self.assertIn('ĐÃ BAN HÀNH', prev_html)






