"""
Education Management - Unit Tests for Dashboard Metrics & Analytics (Dashboard)
Kiểm tra tổng hợp các thẻ chỉ số KPI, dữ liệu biểu đồ xu hướng tháng và tỷ lệ phòng ban.
"""

from django.test import TestCase

from dashboard.services import DashboardMetricsService
from van_ban.models import VanBanDi
from cong_viec.models import CongViec
from ho_so.models import HoSoLuuTru


class DashboardServiceTestCase(TestCase):
    """Kiểm tra dịch vụ phân tích dữ liệu tổng thể"""

    def test_get_summary_cards(self):
        summary = DashboardMetricsService.get_summary_cards()
        self.assertIn('van_ban_di', summary)
        self.assertIn('van_ban_den', summary)
        self.assertIn('cong_viec', summary)
        self.assertIn('ho_so', summary)
        self.assertIsInstance(summary['cong_viec']['kpi_rate'], float)

    def test_get_monthly_chart_data(self):
        chart_data = DashboardMetricsService.get_monthly_chart_data(2026)
        self.assertEqual(len(chart_data['labels']), 12)
        self.assertEqual(len(chart_data['van_ban_di']), 12)
        self.assertEqual(len(chart_data['van_ban_den']), 12)

    def test_get_department_workload(self):
        workload = DashboardMetricsService.get_department_workload()
        self.assertIsInstance(workload, list)
        self.assertGreater(len(workload), 0)
        self.assertIn('phong_ban', workload[0])
        self.assertIn('completion_pct', workload[0])

    def test_api_thong_ke_period_and_drilldown(self):
        from datetime import date
        from van_ban.models import VanBanDen
        from authentication.models import NguoiDung

        user = NguoiDung.objects.create(
            ten_dang_nhap='tk_user',
            ho_va_ten='Cán bộ thống kê',
            vai_tro='CHUYEN_VIEN',
            phong_ban='Phòng Giáo dục Trung học',
            trang_thai='HOAT_DONG',
        )
        VanBanDen.objects.create(
            so_ky_hieu='10/SGD-TEST',
            co_quan_ban_hanh='Bộ GD&ĐT',
            trich_yeu='Công văn kiểm tra Q4',
            loai_van_ban='Công văn',
            ngay_den=date(2026, 11, 15),
        )
        VanBanDi.objects.create(
            trich_yeu='Dự thảo kế hoạch test',
            loai_van_ban='Kế hoạch',
            don_vi_soan_thao='Phòng Giáo dục Trung học',
            noi_nhan='Các trường',
            nguoi_soan=user,
            trang_thai='CHO_VAN_THU_KIEM_TRA',
        )
        CongViec.objects.create(
            ten_cong_viec='Nhiệm vụ test KPI',
            phong_ban='Phòng Giáo dục Trung học',
            han_hoan_thanh=date(2026, 12, 20),
            trang_thai='DANG_THUC_HIEN',
        )

        resp = self.client.get('/api/thong-ke?period=2026')
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertTrue(payload['thanh_cong'])
        self.assertEqual(payload['summary']['vb_den'], 1)
        self.assertEqual(payload['summary']['vb_di'], 1)
        self.assertEqual(payload['summary']['tong_van_ban'], 2)

        detail_resp = self.client.get('/api/thong-ke/chi-tiet?period=2026&type=cong_viec')
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.json()
        self.assertTrue(detail['thanh_cong'])
        self.assertEqual(detail['tong_so'], 1)
        self.assertEqual(detail['du_lieu'][0]['tieu_de'], 'Nhiệm vụ test KPI')
