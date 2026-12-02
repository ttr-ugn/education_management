from datetime import date
from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone

from van_ban.models import VanBanDi, VanBanDen
from cong_viec.models import CongViec
from common.serializers import to_local_datetime


def trang_chu(request):
    """Trang chủ ứng dụng SPA / chuyển hướng."""
    return render(request, 'index.html')


def trang_dashboard(request):
    """Trang tổng quan Dashboard."""
    return render(request, 'dashboard/dashboard.html')


def trang_thong_ke(request):
    """Trang báo cáo thống kê."""
    return render(request, 'dashboard/thong-ke.html')


def _get_period_months(period_code):
    """Trả về danh sách số tháng tương ứng với kỳ lọc (2026, Q4, Q3, T11, T12)."""
    code = (period_code or '2026').strip().upper()
    if code == 'Q4':
        return [10, 11, 12], 'Tháng 10 - Tháng 12 / 2026'
    if code == 'Q3':
        return [7, 8, 9], 'Tháng 7 - Tháng 9 / 2026'
    if code == 'T11':
        return [11], 'Tháng 11 / 2026'
    if code == 'T12':
        return [12], 'Tháng 12 / 2026'
    return [7, 8, 9, 10, 11, 12], 'Tháng 7 - Tháng 12 / 2026'


def _doc_den_month(vb_den):
    dt = vb_den.ngay_den or vb_den.ngay_ban_hanh
    return dt.month if dt else None


def _local_month(dt_value):
    if not dt_value:
        return None
    if isinstance(dt_value, date) and not hasattr(dt_value, 'hour'):
        return dt_value.month
    local_dt = to_local_datetime(dt_value)
    return local_dt.month if local_dt else None


def _normalize_task_bucket(trang_thai):
    st = (trang_thai or '').strip()
    if st in ('HOAN_THANH', 'DA_HOAN_THANH'):
        return 'HOAN_THANH'
    if st == 'QUA_HAN':
        return 'QUA_HAN'
    return 'DANG_THUC_HIEN'


def _short_dept_label(dept):
    raw = (dept or 'Văn phòng Sở').strip()
    mapping = {
        'Phòng Giáo dục Trung học': 'GD Trung học',
        'Phòng Giáo dục Mầm non - Tiểu học': 'Mầm non - TH',
        'Phòng Giáo dục Tiểu học': 'GD Tiểu học',
        'Phòng Kế hoạch - Tài chính': 'Kế hoạch - TC',
        'Phòng Tổ chức cán bộ': 'Tổ chức CB',
        'Phòng Tổ chức Cán bộ': 'Tổ chức CB',
        'Phòng Khảo thí & Quản lý chất lượng': 'Khảo thí & QLCL',
        'Phòng Quản lý chất lượng': 'Quản lý CL',
        'Văn phòng Sở GD&ĐT': 'Văn phòng Sở',
        'Văn phòng Sở': 'Văn phòng Sở',
    }
    if raw in mapping:
        return mapping[raw]
    return raw.replace('Phòng ', '').replace('thành phố Đà Nẵng', '').strip() or 'Khác'


def _collect_period_records(period_code):
    """Lọc danh sách thực tế VanBanDen, VanBanDi, CongViec theo kỳ báo cáo."""
    allowed_months, period_label = _get_period_months(period_code)
    month_set = set(allowed_months)
    all_year = (period_code or '2026').strip().upper() == '2026'

    vb_dens = []
    for vb in VanBanDen.objects.all().order_by('-ngay_den', '-van_ban_id'):
        m = _doc_den_month(vb)
        if all_year or (m in month_set):
            vb_dens.append(vb)

    vb_dis = []
    for vb in VanBanDi.objects.all().order_by('-ngay_tao', '-van_ban_id'):
        m = _local_month(vb.ngay_tao)
        if all_year or (m in month_set):
            vb_dis.append(vb)

    cong_viecs = []
    for cv in CongViec.objects.all().order_by('-ngay_tao', '-cong_viec_id'):
        m = _local_month(cv.ngay_tao)
        if all_year or (m in month_set):
            cong_viecs.append(cv)

    return allowed_months, period_label, vb_dens, vb_dis, cong_viecs


@csrf_exempt
def api_thong_ke(request):
    """
    API tổng hợp số liệu báo cáo thống kê văn bản điều hành và hiệu suất công vụ theo kỳ lọc.
    """
    period = request.GET.get('period', '2026')
    allowed_months, period_label, vb_dens, vb_dis, cong_viecs = _collect_period_records(period)

    vb_den_count = len(vb_dens)
    vb_di_count = len(vb_dis)
    tong_vb = vb_den_count + vb_di_count

    cv_total = len(cong_viecs)
    cv_completed = sum(1 for cv in cong_viecs if _normalize_task_bucket(cv.trang_thai) == 'HOAN_THANH')
    cv_overdue = sum(1 for cv in cong_viecs if _normalize_task_bucket(cv.trang_thai) == 'QUA_HAN')
    cv_in_progress = sum(1 for cv in cong_viecs if _normalize_task_bucket(cv.trang_thai) == 'DANG_THUC_HIEN')

    if cv_total > 0:
        ty_le_dung_han = round(((cv_total - cv_overdue) / cv_total) * 100, 1)
        pct_hoan_thanh = round((cv_completed / cv_total) * 100, 1)
        pct_dang_lam = round((cv_in_progress / cv_total) * 100, 1)
        pct_qua_han = round((cv_overdue / cv_total) * 100, 1)
    else:
        ty_le_dung_han = 100.0
        pct_hoan_thanh = 0.0
        pct_dang_lam = 0.0
        pct_qua_han = 0.0

    # 1. Lưu lượng văn bản đến & đi theo tháng
    thang_labels = [f'Tháng {m}' for m in allowed_months]
    den_by_m = {m: 0 for m in allowed_months}
    di_by_m = {m: 0 for m in allowed_months}
    for vb in vb_dens:
        m = _doc_den_month(vb)
        if m in den_by_m:
            den_by_m[m] += 1
    for vb in vb_dis:
        m = _local_month(vb.ngay_tao)
        if m in di_by_m:
            di_by_m[m] += 1

    # 2. Cơ cấu theo loại văn bản (tính từ cả VB đến & VB đi)
    type_counts = {}
    for vb in vb_dens:
        t = (vb.loai_van_ban or 'Khác').strip()
        type_counts[t] = type_counts.get(t, 0) + 1
    for vb in vb_dis:
        t = (vb.loai_van_ban or 'Khác').strip()
        type_counts[t] = type_counts.get(t, 0) + 1
    sorted_types = sorted(type_counts.items(), key=lambda x: x[1], reverse=True)
    co_cau_labels = [k for k, _ in sorted_types] or ['Công văn']
    co_cau_counts = [v for _, v in sorted_types] or [0]
    total_type_docs = sum(co_cau_counts)
    co_cau_data = [
        round((cnt / total_type_docs) * 100, 1) if total_type_docs > 0 else 0
        for cnt in co_cau_counts
    ]

    # 3. Khối lượng văn bản đi & công việc theo phòng ban
    dept_counts = {}
    for vb in vb_dis:
        lbl = _short_dept_label(vb.don_vi_soan_thao)
        dept_counts[lbl] = dept_counts.get(lbl, 0) + 1
    for cv in cong_viecs:
        lbl = _short_dept_label(cv.phong_ban)
        dept_counts[lbl] = dept_counts.get(lbl, 0) + 1
    sorted_depts = sorted(dept_counts.items(), key=lambda x: x[1], reverse=True)[:8]
    pb_labels = [k for k, _ in sorted_depts] or ['Văn phòng Sở']
    pb_data = [v for _, v in sorted_depts] or [0]

    data = {
        'thanh_cong': True,
        'period': (period or '2026').strip().upper(),
        'period_label': period_label,
        'summary': {
            'tong_van_ban': tong_vb,
            'vb_den': vb_den_count,
            'vb_di': vb_di_count,
            'ty_le_dung_han': ty_le_dung_han,
            'cv_total': cv_total,
        },
        'van_ban_theo_thang': {
            'labels': thang_labels,
            'months': allowed_months,
            'vb_den': [den_by_m[m] for m in allowed_months],
            'vb_di': [di_by_m[m] for m in allowed_months],
        },
        'co_cau_loai_van_ban': {
            'labels': co_cau_labels,
            'data': co_cau_data,
            'counts': co_cau_counts,
        },
        'tinh_hinh_xu_ly_cong_viec': {
            'percent': f'{ty_le_dung_han}%',
            'status_keys': ['HOAN_THANH', 'DANG_THUC_HIEN', 'QUA_HAN'],
            'labels': [
                f'Hoàn thành ({pct_hoan_thanh}%)',
                f'Đang thực hiện ({pct_dang_lam}%)',
                f'Quá hạn ({pct_qua_han}%)',
            ],
            'data': [cv_completed, cv_in_progress, cv_overdue],
            'colors': ['#10b981', '#0284c7', '#f43f5e'],
        },
        'van_ban_theo_phong_ban': {
            'labels': pb_labels,
            'data': pb_data,
        },
    }
    return JsonResponse(data)


@csrf_exempt
def api_thong_ke_chi_tiet(request):
    """API drill-down trả về danh sách hồ sơ/văn bản/công việc khi bấm vào thẻ KPI hoặc biểu đồ."""
    period = request.GET.get('period', '2026')
    detail_type = (request.GET.get('type') or 'tong_vb').strip()
    detail_value = (request.GET.get('value') or '').strip()
    _, period_label, vb_dens, vb_dis, cong_viecs = _collect_period_records(period)

    items = []
    title = 'Chi tiết thống kê'
    target_url = '/pages/dashboard.html'

    def _serialize_vb_den(vb):
        return {
            'loai_muc': 'Văn bản đến',
            'ma': vb.so_ky_hieu or f'VBĐ-{vb.van_ban_id}',
            'tieu_de': vb.trich_yeu,
            'don_vi': vb.co_quan_ban_hanh or 'Cơ quan ngoài',
            'trang_thai': vb.trang_thai,
            'ngay': vb.ngay_den.strftime('%d/%m/%Y') if vb.ngay_den else '',
            'url': f'/pages/van-ban-den/chi-tiet.html?id={vb.van_ban_id}',
        }

    def _serialize_vb_di(vb):
        return {
            'loai_muc': f'VB đi ({vb.loai_van_ban})',
            'ma': vb.so_ky_hieu or f'DT-{vb.van_ban_id}',
            'tieu_de': vb.trich_yeu,
            'don_vi': vb.don_vi_soan_thao or 'Sở GD&ĐT',
            'trang_thai': vb.trang_thai,
            'ngay': to_local_datetime(vb.ngay_tao).strftime('%d/%m/%Y') if vb.ngay_tao else '',
            'url': f'/pages/van-ban-di/danh-sach.html?id={vb.van_ban_id}',
        }

    def _serialize_cv(cv):
        return {
            'loai_muc': 'Công việc',
            'ma': cv.so_ky_hieu_vb or f'CV-{cv.cong_viec_id}',
            'tieu_de': cv.ten_cong_viec,
            'don_vi': cv.phong_ban or 'Văn phòng Sở',
            'trang_thai': f'{cv.trang_thai} ({cv.tien_do}%)',
            'ngay': cv.han_hoan_thanh.strftime('%d/%m/%Y') if cv.han_hoan_thanh else '',
            'url': f'/pages/cong-viec/danh-sach.html?id={cv.cong_viec_id}',
        }

    if detail_type == 'tong_vb':
        title = f'Tổng hợp Văn bản đến & đi ({period_label})'
        target_url = '/pages/van-ban-di/danh-sach.html'
        items = [_serialize_vb_di(vb) for vb in vb_dis] + [_serialize_vb_den(vb) for vb in vb_dens]
    elif detail_type == 'vb_den':
        title = f'Văn bản đến các cấp ({period_label})'
        target_url = '/pages/van-ban-den/danh-sach.html'
        items = [_serialize_vb_den(vb) for vb in vb_dens]
    elif detail_type == 'vb_di':
        title = f'Văn bản đi & phát hành ({period_label})'
        target_url = '/pages/van-ban-di/danh-sach.html'
        items = [_serialize_vb_di(vb) for vb in vb_dis]
    elif detail_type == 'cong_viec':
        title = f'Tất cả nhiệm vụ công việc ({period_label})'
        target_url = '/pages/cong-viec/danh-sach.html'
        items = [_serialize_cv(cv) for cv in cong_viecs]
    elif detail_type == 'thang':
        try:
            m = int(detail_value)
        except ValueError:
            m = None
        title = f'Văn bản đến & đi trong Tháng {m or "?"}'
        target_url = '/pages/van-ban-di/danh-sach.html'
        items = (
            [_serialize_vb_di(vb) for vb in vb_dis if _local_month(vb.ngay_tao) == m]
            + [_serialize_vb_den(vb) for vb in vb_dens if _doc_den_month(vb) == m]
        )
    elif detail_type == 'trang_thai_cv':
        bucket = detail_value or 'DANG_THUC_HIEN'
        labels_map = {
            'HOAN_THANH': 'Công việc đã hoàn thành',
            'DANG_THUC_HIEN': 'Công việc đang thực hiện',
            'QUA_HAN': 'Công việc quá hạn',
        }
        title = labels_map.get(bucket, 'Danh sách công việc')
        target_url = f'/pages/cong-viec/danh-sach.html?trang_thai={bucket}'
        items = [_serialize_cv(cv) for cv in cong_viecs if _normalize_task_bucket(cv.trang_thai) == bucket]
    elif detail_type == 'loai_van_ban':
        title = f'Văn bản thuộc thể loại: {detail_value}'
        target_url = '/pages/van-ban-di/danh-sach.html'
        items = (
            [_serialize_vb_di(vb) for vb in vb_dis if (vb.loai_van_ban or 'Khác').strip() == detail_value]
            + [_serialize_vb_den(vb) for vb in vb_dens if (vb.loai_van_ban or 'Khác').strip() == detail_value]
        )
    elif detail_type == 'phong_ban':
        title = f'Hồ sơ văn bản & công việc: {detail_value}'
        target_url = '/pages/cong-viec/danh-sach.html'
        items = (
            [_serialize_vb_di(vb) for vb in vb_dis if _short_dept_label(vb.don_vi_soan_thao) == detail_value]
            + [_serialize_cv(cv) for cv in cong_viecs if _short_dept_label(cv.phong_ban) == detail_value]
        )

    return JsonResponse({
        'thanh_cong': True,
        'title': title,
        'target_url': target_url,
        'tong_so': len(items),
        'du_lieu': items,
    })
