"""Tests for Ho So Luu Tru archival document APIs, preview, and download endpoints."""

import json
import tempfile
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

from django.test import Client, TestCase, override_settings

from authentication.models import NguoiDung
from common.constants import ThoiHanBaoQuan, TrangThaiHoSo, VaiTroNguoiDung
from ho_so.models import HoSoLuuTru, VanBanBanHanh
from ho_so.services import ArchivalDocumentService


class _TagBalanceParser(HTMLParser):
    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img",
        "input", "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self):
        super().__init__()
        self.stack = []
        self.errors = []
        self.parent_map = {}

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        elem_id = attr_map.get("id")
        if elem_id:
            self.parent_map[elem_id] = [item[1] for item in self.stack if item[1]]
        if tag not in self.VOID_TAGS:
            self.stack.append((tag, elem_id))

    def handle_endtag(self, tag):
        if tag in self.VOID_TAGS:
            return
        if not self.stack:
            self.errors.append(f"Unexpected </{tag}>")
            return
        if self.stack[-1][0] == tag:
            self.stack.pop()
            return
        self.errors.append(f"Mismatched </{tag}> (expected </{self.stack[-1][0]}>)")
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx][0] == tag:
                del self.stack[idx:]
                break


class HoSoDocumentAPITestCase(TestCase):
    """Kiểm thử API văn bản trong hồ sơ, xem trước A4/PDF và tải về."""

    def setUp(self):
        self.client = Client()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.media_root = Path(self.temp_dir.name)
        pdf_dir = self.media_root / "van_ban_dieu_hanh"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        (pdf_dir / "sample.pdf").write_bytes(b"%PDF-1.4\n%MockPDFContent\n")

        self.creator = NguoiDung.objects.create(
            ten_dang_nhap="vanthu_test_api",
            mat_khau_hash="hashed_pw",
            ho_va_ten="Nguyễn Thị Văn Thư",
            vai_tro=VaiTroNguoiDung.VAN_THU,
            phong_ban="Văn phòng Sở GD&ĐT",
        )
        self.dossier = HoSoLuuTru.objects.create(
            ma_ho_so="HS-2026-GDTrH-901",
            tieu_de="Hồ sơ kiểm thử chỉ đạo chuyên môn",
            don_vi="Phòng Giáo dục Trung học",
            nguoi_lap=self.creator,
            nam_tai_lieu=2026,
            thoi_han_bao_quan=ThoiHanBaoQuan.MUOI_NAM,
            so_luong_van_ban=2,
            tinh_trang=TrangThaiHoSo.DANG_THU_THAP,
        )
        self.pdf_doc = VanBanBanHanh.objects.create(
            so_ky_hieu="1752/QĐ-SGDĐT",
            trich_yeu="Quyết định phê duyệt chỉ tiêu tuyển sinh lớp 10",
            loai_van_ban="Quyết định",
            co_quan_ban_hanh="Sở Giáo dục và Đào tạo TP. Đà Nẵng",
            nguoi_ky="Lê Thị Bích Thuận",
            chuc_vu_nguoi_ky="Giám đốc Sở GD&ĐT",
            ngay_ky=date(2026, 8, 12),
            ngay_ban_hanh=date(2026, 8, 12),
            ho_so=self.dossier,
            tep_dinh_kem="van_ban_dieu_hanh/sample.pdf",
        )
        self.html_doc = VanBanBanHanh.objects.create(
            so_ky_hieu="125/SGDĐT-GDTrH",
            trich_yeu="Hướng dẫn thi học sinh giỏi <script>alert(1)</script>",
            loai_van_ban="Hướng dẫn",
            co_quan_ban_hanh="Phòng Giáo dục Trung học - Sở GD&ĐT TP. Đà Nẵng",
            nguoi_ky="Mai Tấn Linh",
            chuc_vu_nguoi_ky="Phó Giám đốc Sở GD&ĐT",
            ngay_ky=date(2026, 9, 8),
            ngay_ban_hanh=date(2026, 9, 8),
            ho_so=self.dossier,
            tep_dinh_kem=None,
        )
        self.available_doc = VanBanBanHanh.objects.create(
            so_ky_hieu="89/TTr-SGDĐT",
            trich_yeu="Tờ trình phê duyệt Đề án Chuyển đổi số",
            loai_van_ban="Tờ trình",
            co_quan_ban_hanh="Phòng Kế hoạch - Tài chính",
            nguoi_ky="Lê Thị Bích Thuận",
            chuc_vu_nguoi_ky="Giám đốc Sở GD&ĐT",
            ngay_ky=date(2026, 10, 20),
            ngay_ban_hanh=date(2026, 10, 20),
            ho_so=None,
            tep_dinh_kem=None,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_list_and_available_documents_include_preview_and_download_urls(self):
        with override_settings(MEDIA_ROOT=str(self.media_root), MEDIA_URL="/media/"):
            res = self.client.get(f"/api/ho-so/{self.dossier.ho_so_id}/van-ban")
            self.assertEqual(res.status_code, 200)
            payload = json.loads(res.content.decode("utf-8"))
            self.assertTrue(payload["thanh_cong"])
            self.assertEqual(payload["tong_so"], 2)

            by_code = {item["so_ky_hieu"]: item for item in payload["du_lieu"]}
            pdf_item = by_code["1752/QĐ-SGDĐT"]
            html_item = by_code["125/SGDĐT-GDTrH"]

            self.assertEqual(pdf_item["preview_url"], "/media/van_ban_dieu_hanh/sample.pdf")
            self.assertEqual(pdf_item["nguon"], "PDF gốc lưu trữ")
            self.assertEqual(
                html_item["preview_url"],
                f"/api/ho-so/van-ban/{self.html_doc.van_ban_id}/xem-truoc",
            )
            self.assertEqual(html_item["nguon"], "Văn bản ban hành điện tử")
            self.assertEqual(
                html_item["don_vi_soan_thao"],
                "Phòng Giáo dục Trung học - Sở GD&ĐT TP. Đà Nẵng",
            )

            avail_res = self.client.get(
                f"/api/ho-so/{self.dossier.ho_so_id}/van-ban-kha-dung"
            )
            self.assertEqual(avail_res.status_code, 200)
            avail_payload = json.loads(avail_res.content.decode("utf-8"))
            self.assertEqual(avail_payload["tong_so"], 1)
            self.assertEqual(avail_payload["du_lieu"][0]["so_ky_hieu"], "89/TTr-SGDĐT")

    def test_html_preview_and_word_download(self):
        res_preview = self.client.get(
            f"/api/ho-so/van-ban/{self.html_doc.van_ban_id}/xem-truoc"
        )
        self.assertEqual(res_preview.status_code, 200)
        body = res_preview.content.decode("utf-8")
        self.assertIn("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)
        self.assertNotIn("<script>alert(1)</script>", body)

        res_download = self.client.get(
            f"/api/ho-so/van-ban/{self.html_doc.van_ban_id}/tai-ve"
        )
        self.assertEqual(res_download.status_code, 200)
        self.assertIn("application/msword", res_download["Content-Type"])
        self.assertIn('attachment; filename="', res_download["Content-Disposition"])
        self.assertTrue(res_download["Content-Disposition"].endswith('.doc"'))

    def test_pdf_preview_download_and_path_traversal_guard(self):
        with override_settings(MEDIA_ROOT=str(self.media_root), MEDIA_URL="/media/"):
            res_preview = self.client.get(
                f"/api/ho-so/van-ban/{self.pdf_doc.van_ban_id}/xem-truoc"
            )
            self.assertEqual(res_preview.status_code, 200)
            self.assertEqual(res_preview["Content-Type"], "application/pdf")
            preview_bytes = b"".join(res_preview.streaming_content)
            res_preview.close()
            self.assertTrue(preview_bytes.startswith(b"%PDF-1.4"))

            res_dl = self.client.get(
                f"/api/ho-so/van-ban/{self.pdf_doc.van_ban_id}/tai-ve"
            )
            self.assertEqual(res_dl.status_code, 200)
            self.assertIn("attachment;", res_dl["Content-Disposition"])
            self.assertIn("sample.pdf", res_dl["Content-Disposition"])
            b"".join(res_dl.streaming_content)
            res_dl.close()

            url, disk_path, is_pdf = ArchivalDocumentService.resolve_attachment(
                "../../education_management/settings.py"
            )
            self.assertIsNone(url)
            self.assertIsNone(disk_path)
            self.assertFalse(is_pdf)

    def test_chi_tiet_html_has_balanced_modals_and_missing_doc_returns_404(self):
        res_page = self.client.get("/pages/ho-so/chi-tiet.html")
        self.assertEqual(res_page.status_code, 200)
        parser = _TagBalanceParser()
        parser.feed(res_page.content.decode("utf-8"))
        self.assertEqual(parser.errors, [])
        self.assertEqual(parser.stack, [])
        self.assertNotIn("modalAddDoc", parser.parent_map.get("previewModal", []))

        res_404 = self.client.get("/api/ho-so/van-ban/999999/xem-truoc")
        self.assertEqual(res_404.status_code, 404)

    def test_create_ho_so_duplicate_code_and_invalid_year_return_400_instead_of_500(self):
        session = self.client.session
        session["user_id"] = self.creator.pk
        session.save()

        # Trùng mã hồ sơ (không phân biệt hoa/thường) phải trả về HTTP 400 với thông báo rõ ràng
        res_dup = self.client.post(
            "/api/ho-so",
            data=json.dumps({
                "ma_ho_so": self.dossier.ma_ho_so.lower(),
                "tieu_de": "Hồ sơ trùng mã",
                "nam_tai_lieu": 2026,
            }),
            content_type="application/json",
        )
        self.assertEqual(res_dup.status_code, 400)
        self.assertFalse(res_dup.json()["thanh_cong"])
        self.assertIn("đã tồn tại", res_dup.json()["thong_bao"])

        # Năm không hợp lệ trả về HTTP 400
        res_bad_year = self.client.post(
            "/api/ho-so",
            data=json.dumps({
                "ma_ho_so": "HS-2026-NEW-100",
                "tieu_de": "Hồ sơ hợp lệ nhưng sai năm",
                "nam_tai_lieu": "invalid-year",
            }),
            content_type="application/json",
        )
        self.assertEqual(res_bad_year.status_code, 400)

        # Tạo mới với mã duy nhất thành công
        res_ok = self.client.post(
            "/api/ho-so",
            data=json.dumps({
                "ma_ho_so": "HS-2026-NEW-101",
                "tieu_de": "Hồ sơ rà soát mới 2026",
                "nam_tai_lieu": 2026,
                "thoi_han_bao_quan": "Vĩnh viễn",
                "don_vi": "Văn phòng Sở GD&ĐT",
            }),
            content_type="application/json",
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertTrue(res_ok.json()["thanh_cong"])
        self.assertTrue(HoSoLuuTru.objects.filter(ma_ho_so="HS-2026-NEW-101").exists())

    def test_new_dossier_can_list_and_add_published_van_ban_di_from_other_dossier(self):
        from van_ban.models import VanBanDi

        session = self.client.session
        session["user_id"] = self.creator.pk
        session.save()

        new_hs = HoSoLuuTru.objects.create(
            ma_ho_so="HS-2026-NEW-202",
            tieu_de="Hồ sơ mới kiểm tra bổ sung văn bản 1225",
            don_vi="Văn phòng Sở GD&ĐT",
            nguoi_lap=self.creator,
            nam_tai_lieu=2026,
            tinh_trang=TrangThaiHoSo.DANG_THU_THAP,
        )

        # Tạo 1 VanBanDi đã ban hành với số 1225/SGDĐT-VP (dù chưa đồng bộ hoặc đang ở hồ sơ khác)
        published_vb = VanBanDi.objects.create(
            so_ky_hieu="1225/SGDĐT-VP",
            trich_yeu="V/v triển khai thực hiện nhiệm vụ: rà soát",
            loai_van_ban="Công văn",
            don_vi_soan_thao="Văn phòng Sở",
            nguoi_soan=self.creator,
            lanh_dao_ky_ten="Lê Thị Bích Thuận",
            trang_thai="DA_BAN_HANH",
        )

        # Modal "+ Thêm văn bản vào hồ sơ" trên hồ sơ mới phải thấy được cả văn bản đã ban hành 1225/SGDĐT-VP
        # lẫn văn bản thuộc hồ sơ cũ (self.pdf_doc)
        avail_res = self.client.get(f"/api/ho-so/{new_hs.ho_so_id}/van-ban-kha-dung")
        self.assertEqual(avail_res.status_code, 200)
        avail_docs = avail_res.json()["du_lieu"]
        codes = {d["so_ky_hieu"] for d in avail_docs}
        self.assertIn("1225/SGDĐT-VP", codes)
        self.assertIn(self.pdf_doc.so_ky_hieu, codes)

        target_item = next(d for d in avail_docs if d["so_ky_hieu"] == "1225/SGDĐT-VP")
        res_add = self.client.post(
            f"/api/ho-so/{new_hs.ho_so_id}/them-van-ban",
            data=json.dumps({"van_ban_id": target_item["van_ban_id"], "nguon": target_item["nguon"]}),
            content_type="application/json",
        )
        self.assertEqual(res_add.status_code, 200)
        self.assertTrue(res_add.json()["thanh_cong"])

        new_hs.refresh_from_db()
        self.assertEqual(new_hs.so_luong_van_ban, 1)
        new_docs = self.client.get(f"/api/ho-so/{new_hs.ho_so_id}/van-ban").json()["du_lieu"]
        self.assertEqual(new_docs[0]["so_ky_hieu"], "1225/SGDĐT-VP")

        # Chuyển thử 1 văn bản từ self.dossier sang new_hs và kiểm tra cập nhật số lượng 2 bên
        res_move = self.client.post(
            f"/api/ho-so/{new_hs.ho_so_id}/them-van-ban",
            data=json.dumps({"van_ban_id": self.pdf_doc.van_ban_id}),
            content_type="application/json",
        )
        self.assertEqual(res_move.status_code, 200)
        new_hs.refresh_from_db()
        self.dossier.refresh_from_db()
        self.assertEqual(new_hs.so_luong_van_ban, 2)
        self.assertEqual(self.dossier.so_luong_van_ban, 1)
        self.assertEqual(published_vb.trang_thai, "DA_BAN_HANH")
