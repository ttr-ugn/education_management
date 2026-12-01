"""
Education Management - Unit Tests for Notification Service (Thong Bao)
Kiểm tra nghiệp vụ gửi thông báo, tính số lượng chưa đọc phục vụ badge header (2s polling) và đánh dấu đã xem.
"""

from django.test import TestCase

from authentication.models import NguoiDung
from thong_bao.models import ThongBao, ThongBaoDaDoc
from thong_bao.services import (
    NotificationPushService,
    NotificationReadService,
)
from common.constants import VaiTroNguoiDung, LoaiThongBao, MucDoUuTien


class ThongBaoServiceTestCase(TestCase):
    """Kiểm tra dịch vụ thông báo thời gian thực"""

    def setUp(self):
        self.user1 = NguoiDung.objects.create(
            ten_dang_nhap="chuyenvien_tb",
            ho_va_ten="Trần Văn Minh",
            email="minh.tv@danang.edu.vn",
            vai_tro=VaiTroNguoiDung.CHUYEN_VIEN
        )
        self.user1.set_password("Pass@123")
        self.user1.save()

        self.user2 = NguoiDung.objects.create(
            ten_dang_nhap="lanhdao_tb",
            ho_va_ten="Lê Thị Bích Thuận",
            email="thuan.ltb@danang.gov.vn",
            vai_tro=VaiTroNguoiDung.LANH_DAO
        )
        self.user2.set_password("Pass@123")
        self.user2.save()

    def test_personal_notification_and_unread_count(self):
        # Ban đầu chưa có thông báo
        self.assertEqual(NotificationReadService.get_unread_count(self.user1), 0)

        # Gửi 2 thông báo cá nhân
        n1 = NotificationPushService.push_personal_notification(
            recipient=self.user1,
            title="Nhiệm vụ mới",
            content="Đồng chí vừa được giao nhiệm vụ chuẩn bị báo cáo tháng",
            loai=LoaiThongBao.CONG_VIEC,
            sender=self.user2
        )
        n2 = NotificationPushService.push_personal_notification(
            recipient=self.user1,
            title="Văn bản đến mới",
            content="Văn bản đến số 12/BGDĐT cần xử lý",
            loai=LoaiThongBao.VAN_BAN,
            sender=self.user2
        )

        # Kiểm tra số lượng chưa đọc tăng lên 2
        self.assertEqual(NotificationReadService.get_unread_count(self.user1), 2)

        # Đánh dấu đọc 1 thông báo
        NotificationReadService.mark_as_read(n1.thong_bao_id, self.user1)
        self.assertEqual(NotificationReadService.get_unread_count(self.user1), 1)

        # Đánh dấu đọc tất cả
        NotificationReadService.mark_all_as_read(self.user1)
        self.assertEqual(NotificationReadService.get_unread_count(self.user1), 0)

    def test_broadcast_notification(self):
        # Gửi thông báo chung toàn cơ quan (nguoi_nhan = None)
        NotificationPushService.broadcast_to_all(
            title="Lịch họp giao ban đầu tuần",
            content="Kính mời toàn thể cán bộ dự họp giao ban trực tuyến lúc 8h00 thứ Hai",
            sender=self.user2
        )

        # Cả user1 và user2 đều có 1 thông báo chưa đọc
        self.assertEqual(NotificationReadService.get_unread_count(self.user1), 1)
        self.assertEqual(NotificationReadService.get_unread_count(self.user2), 1)


class ThongBaoRoutesAndApiTestCase(TestCase):
    """Kiểm tra trang Tất cả thông báo và API danh sách/tạo mới."""

    def setUp(self):
        self.user_vt = NguoiDung.objects.create(
            ten_dang_nhap="vanthu_tb_test",
            ho_va_ten="Nguyễn Thị Thu Hằng",
            email="hang.ntt@danang.gov.vn",
            vai_tro=VaiTroNguoiDung.VAN_THU,
        )
        self.user_vt.set_password("Pass@123")
        self.user_vt.save()

        self.user_cv = NguoiDung.objects.create(
            ten_dang_nhap="chuyenvien_tb_test",
            ho_va_ten="Nguyễn Văn Nam",
            email="nam.nv@danang.gov.vn",
            vai_tro=VaiTroNguoiDung.CHUYEN_VIEN,
        )
        self.user_cv.set_password("Pass@123")
        self.user_cv.save()

    def test_all_notifications_routes_render_tat_ca_thong_bao(self):
        for path in ("/pages/thong-bao.html", "/pages/thong-bao/tat-ca.html", "/thong-bao/tat-ca/"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, msg=f"Route {path} failed")
            html = resp.content.decode("utf-8")
            self.assertIn("Tất cả thông báo", html)
            self.assertNotIn("Thông báo điều hành", html)
            self.assertIn('id="notifDetailModal"', html)

    def test_api_list_returns_all_notifications_without_cap_and_supports_limit(self):
        for idx in range(22):
            NotificationPushService.broadcast_to_all(
                title=f"Thông báo hệ thống #{idx + 1}",
                content=f"Nội dung thông báo #{idx + 1}",
                sender=self.user_vt,
            )

        session = self.client.session
        session["user_id"] = self.user_cv.pk
        session.save()

        resp_all = self.client.get("/api/thong-bao")
        self.assertEqual(resp_all.status_code, 200)
        payload_all = resp_all.json()
        self.assertTrue(payload_all["thanh_cong"])
        self.assertEqual(payload_all["tong_so"], 22)
        self.assertEqual(len(payload_all["du_lieu"]), 22)

        resp_limited = self.client.get("/api/thong-bao?limit=5")
        self.assertEqual(resp_limited.status_code, 200)
        payload_limited = resp_limited.json()
        self.assertEqual(len(payload_limited["du_lieu"]), 5)

    def test_api_post_respects_recipient_and_lien_ket(self):
        import json

        session = self.client.session
        session["user_id"] = self.user_vt.pk
        session.save()

        resp_broadcast = self.client.post(
            "/api/thong-bao",
            data=json.dumps({
                "tieu_de": "Thông báo họp toàn cơ quan",
                "noi_dung": "Họp trực tuyến lúc 14h",
                "loai": "Cuộc họp",
                "nguoi_nhan_id": None,
                "lien_ket": None,
            }),
            content_type="application/json",
        )
        self.assertEqual(resp_broadcast.status_code, 200)
        b_data = resp_broadcast.json()["du_lieu"]
        self.assertIsNone(b_data["nguoi_nhan_id"])
        self.assertEqual(b_data["lien_ket"], "")

        resp_personal = self.client.post(
            "/api/thong-bao",
            data=json.dumps({
                "tieu_de": "Nhắc xử lý công việc",
                "noi_dung": "Cập nhật tiến độ nhiệm vụ #7",
                "loai": "Nhắc nhở",
                "nguoi_nhan_id": self.user_cv.pk,
                "lien_ket": "/pages/cong-viec/xu-ly.html?id=7",
            }),
            content_type="application/json",
        )
        self.assertEqual(resp_personal.status_code, 200)
        p_data = resp_personal.json()["du_lieu"]
        self.assertEqual(p_data["nguoi_nhan_id"], self.user_cv.pk)
        self.assertEqual(p_data["lien_ket"], "/pages/cong-viec/xu-ly.html?id=7")

    def test_api_sanitizes_dashboard_links_and_supports_detail_get(self):
        stale = ThongBao.objects.create(
            tieu_de="Lịch họp giao ban tháng",
            noi_dung="Họp lúc 8h",
            loai="Cuộc họp",
            nguoi_gui=self.user_vt,
            nguoi_nhan=None,
            lien_ket="/pages/dashboard.html",
        )
        wrong_tet = ThongBao.objects.create(
            tieu_de="Thông báo kế hoạch nghỉ Tết Dương lịch",
            noi_dung="Đăng ký trực Tết",
            loai="Chỉ đạo",
            nguoi_gui=self.user_vt,
            nguoi_nhan=None,
            lien_ket="/pages/van-ban-di/ban-hanh.html",
        )

        session = self.client.session
        session["user_id"] = self.user_cv.pk
        session.save()

        resp_list = self.client.get("/api/thong-bao")
        self.assertEqual(resp_list.status_code, 200)
        by_id = {row["id"]: row for row in resp_list.json()["du_lieu"]}
        self.assertEqual(by_id[stale.thong_bao_id]["lien_ket"], "")
        self.assertEqual(by_id[wrong_tet.thong_bao_id]["lien_ket"], "")

        resp_detail = self.client.get(f"/api/thong-bao/{stale.thong_bao_id}")
        self.assertEqual(resp_detail.status_code, 200)
        self.assertEqual(resp_detail.json()["du_lieu"]["lien_ket"], "")

    def test_templates_and_static_scripts_have_no_broken_bell_paths(self):
        from pathlib import Path
        from django.conf import settings

        base_dir = Path(settings.BASE_DIR)
        bell_js = (base_dir / "static/js/core/notification-bell.js").read_text(encoding="utf-8")
        self.assertNotIn("update: updateBellStats", bell_js)
        self.assertNotIn("`${rootPath}thong-bao.html`", bell_js)

        resp = self.client.get("/pages/thong-bao/tat-ca.html")
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertNotIn("../js/mock/du-lieu-thong-bao.js", html)
        self.assertIn("notification-bell.js?v=20261201_03", html)
        self.assertIn("auth-guard.js?v=20261201_02", html)

    def test_timestamps_are_formatted_in_asia_ho_chi_minh_localtime(self):
        from datetime import datetime, timezone as dt_timezone

        tb = ThongBao.objects.create(
            tieu_de="Kiểm tra múi giờ",
            noi_dung="Giờ Việt Nam +07:00",
            nguoi_gui=self.user_vt,
        )
        # Đặt cứng mốc 04:15:30 UTC => phải hiển thị 11:15:30 theo Asia/Ho_Chi_Minh (+07:00)
        fixed_utc = datetime(2026, 12, 1, 4, 15, 30, tzinfo=dt_timezone.utc)
        ThongBao.objects.filter(pk=tb.pk).update(ngay_tao=fixed_utc)
        tb.refresh_from_db()

        self.assertEqual(tb.to_dict()["thoi_gian"], "2026-12-01 11:15:30")
        notifs = NotificationReadService.get_user_notifications(self.user_vt)
        matched = next(n for n in notifs if n["id"] == tb.thong_bao_id)
        self.assertEqual(matched["thoi_gian"], "2026-12-01 11:15:30")

    def test_notification_visibility_respects_user_and_role_permissions(self):
        lanh_dao = NguoiDung.objects.create(
            ten_dang_nhap="lanhdao_rbac",
            ho_va_ten="Lê Thị Bích Thuận",
            email="ld_rbac@danang.gov.vn",
            vai_tro=VaiTroNguoiDung.LANH_DAO,
            trang_thai="HOAT_DONG",
        )
        lanh_dao.set_password("Pass@123")
        lanh_dao.save()

        cv_other = NguoiDung.objects.create(
            ten_dang_nhap="chuyenvien_other",
            ho_va_ten="Phạm Thị Thùy Dung",
            email="dung_rbac@danang.edu.vn",
            vai_tro=VaiTroNguoiDung.CHUYEN_VIEN,
            trang_thai="HOAT_DONG",
        )
        cv_other.set_password("Pass@123")
        cv_other.save()

        # 1. Cá nhân cho cv_other -> user_cv không thấy
        private_other = ThongBao.objects.create(
            tieu_de="Nhiệm vụ riêng của Dung",
            noi_dung="Xử lý hồ sơ riêng",
            loai="Nhiệm vụ",
            nguoi_gui=self.user_vt,
            nguoi_nhan=cv_other,
            lien_ket="/pages/cong-viec/xu-ly.html?id=99",
        )
        # 2. Broadcast trỏ trang của Lãnh đạo -> chỉ LANH_DAO thấy
        leader_only = ThongBao.objects.create(
            tieu_de="Trình Lãnh đạo ký dự thảo",
            noi_dung="Dự thảo đang chờ ký",
            loai="Văn bản đi",
            nguoi_gui=self.user_vt,
            nguoi_nhan=None,
            lien_ket="/pages/van-ban-di/phe-duyet.html?id=5",
        )
        # 3. Broadcast trỏ trang của Văn thư -> chỉ VAN_THU thấy
        clerk_only = ThongBao.objects.create(
            tieu_de="Dự thảo mới chờ kiểm tra",
            noi_dung="Chờ kiểm tra thể thức",
            loai="Văn bản đi",
            nguoi_gui=cv_other,
            nguoi_nhan=None,
            lien_ket="/pages/van-ban-di/kiem-tra.html?id=5",
        )
        # 4. Broadcast giao nhiệm vụ chung -> VAN_THU và LANH_DAO thấy, không spam Chuyên viên khác
        task_broadcast = ThongBao.objects.create(
            tieu_de="Giao nhiệm vụ: Kiểm tra cuối năm",
            noi_dung="Theo dõi tiến độ",
            loai="Nhiệm vụ",
            nguoi_gui=self.user_vt,
            nguoi_nhan=None,
            lien_ket="/pages/cong-viec/danh-sach.html",
        )
        # 5. Thông báo chung toàn cơ quan -> mọi vai trò đều thấy
        public_notice = ThongBao.objects.create(
            tieu_de="Thông báo nghỉ lễ Quốc khánh",
            noi_dung="Lịch nghỉ chung toàn Sở",
            loai="Hệ thống",
            nguoi_gui=self.user_vt,
            nguoi_nhan=None,
            lien_ket=None,
        )

        cv_ids = {n["id"] for n in NotificationReadService.get_user_notifications(self.user_cv)}
        self.assertEqual(cv_ids, {public_notice.thong_bao_id})
        self.assertEqual(NotificationReadService.get_unread_count(self.user_cv), 1)

        ld_ids = {n["id"] for n in NotificationReadService.get_user_notifications(lanh_dao)}
        self.assertEqual(ld_ids, {leader_only.thong_bao_id, task_broadcast.thong_bao_id, public_notice.thong_bao_id})

        vt_ids = {n["id"] for n in NotificationReadService.get_user_notifications(self.user_vt)}
        self.assertEqual(vt_ids, {clerk_only.thong_bao_id, task_broadcast.thong_bao_id, public_notice.thong_bao_id})

        # Kiểm tra API GET chi tiết trả về 403 nếu user không được phép xem thông báo
        session = self.client.session
        session["user_id"] = self.user_cv.pk
        session.save()
        self.assertEqual(self.client.get(f"/api/thong-bao/{private_other.thong_bao_id}").status_code, 403)
        self.assertEqual(self.client.get(f"/api/thong-bao/{leader_only.thong_bao_id}").status_code, 403)
        self.assertEqual(self.client.get(f"/api/thong-bao/{public_notice.thong_bao_id}").status_code, 200)





