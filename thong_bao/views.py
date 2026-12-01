import json
from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q
from .models import ThongBao, ThongBaoDaDoc
from .services import NotificationPushService, NotificationReadService
from authentication.models import NguoiDung


def trang_thong_bao(request):
    """Trang giao diện Tất cả thông báo và nhắc nhở hệ thống."""
    return render(request, 'thong_bao/thong-bao.html')


# ==============================================================================
# API THÔNG BÁO & NHẮC NHỞ
# ==============================================================================

@csrf_exempt
def api_thong_bao_list(request):
    """Danh sách toàn bộ thông báo của người dùng hoặc tạo mới thông báo."""
    if request.method == 'GET':
        user_id = request.session.get('user_id')
        user = NguoiDung.objects.filter(pk=user_id).first() if user_id else None

        raw_limit = request.GET.get('limit')
        try:
            limit = int(raw_limit) if raw_limit else None
        except (TypeError, ValueError):
            limit = None

        data = NotificationReadService.get_user_notifications(user, limit=limit) if user else []

        return JsonResponse({'thanh_cong': True, 'du_lieu': data, 'tong_so': len(data)})

    elif request.method == 'POST':
        try:
            data = json.loads(request.body.decode('utf-8'))
        except Exception:
            data = request.POST

        user_id = request.session.get('user_id')
        user = NguoiDung.objects.filter(pk=user_id).first() if user_id else NguoiDung.objects.first()

        recipient_id = data.get('nguoi_nhan_id')
        recipient = NguoiDung.objects.filter(pk=recipient_id).first() if recipient_id else None

        tb = ThongBao.objects.create(
            tieu_de=data.get('tieu_de', 'Thông báo mới'),
            noi_dung=data.get('noi_dung', ''),
            loai=data.get('loai', 'Hệ thống'),
            muc_do=data.get('muc_do', 'Bình thường'),
            nguoi_gui=user,
            nguoi_nhan=recipient,
            lien_ket=data.get('lien_ket') or None,
        )
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Tạo thông báo thành công!', 'du_lieu': tb.to_dict()})

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)


@csrf_exempt
def api_thong_bao_dem_chua_doc(request):
    """Đếm số thông báo chưa đọc và nhiệm vụ đến hạn phục vụ badge real-time mỗi 2 giây."""
    from datetime import date, timedelta
    from cong_viec.models import CongViec

    user_id = request.session.get('user_id')
    user = NguoiDung.objects.filter(pk=user_id).first() if user_id else None

    if user:
        chua_doc = NotificationReadService.get_unread_count(user)
    else:
        chua_doc = 0

    today = date.today()
    due_threshold = today + timedelta(days=2)
    task_qs = CongViec.objects.filter(
        trang_thai__in=['CHUA_THUC_HIEN', 'DANG_THUC_HIEN'],
        han_hoan_thanh__lte=due_threshold
    )
    if user and user.vai_tro == 'CHUYEN_VIEN':
        task_qs = task_qs.filter(nguoi_xu_ly=user)
    den_han = task_qs.count()

    return JsonResponse({
        'thanh_cong': True,
        'chua_doc': chua_doc,
        'den_han': den_han
    })


@csrf_exempt
def api_thong_bao_kiem_tra_den_han(request):
    """Kiểm tra việc đến hạn."""
    return JsonResponse({
        'thanh_cong': True,
        'nhac_nho_den_han': [],
        'so_luong': 0
    })


@csrf_exempt
def api_thong_bao_da_doc(request, thong_bao_id):
    """Đánh dấu thông báo đã đọc."""
    user_id = request.session.get('user_id')
    user = NguoiDung.objects.filter(pk=user_id).first() if user_id else NguoiDung.objects.first()

    if user:
        NotificationReadService.mark_as_read(thong_bao_id, user)

    return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã đánh dấu thông báo là đã đọc.'})


@csrf_exempt
def api_thong_bao_doc_tat_ca(request):
    """Đánh dấu toàn bộ thông báo đã đọc."""
    user_id = request.session.get('user_id')
    user = NguoiDung.objects.filter(pk=user_id).first() if user_id else NguoiDung.objects.first()

    if user:
        NotificationReadService.mark_all_as_read(user)

    return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã đánh dấu tất cả là đã đọc.'})


@csrf_exempt
def api_thong_bao_detail(request, thong_bao_id):
    """Chi tiết hoặc xóa thông báo."""
    if request.method == 'GET':
        tb = ThongBao.objects.select_related('nguoi_gui').filter(pk=thong_bao_id).first()
        if not tb:
            return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy thông báo.'}, status=404)
        user_id = request.session.get('user_id')
        user = NguoiDung.objects.filter(pk=user_id).first() if user_id else None
        if user and not NotificationReadService.is_notification_visible_to_user(tb, user):
            return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không có quyền truy cập thông báo này.'}, status=403)
        payload = tb.to_dict()
        payload['lien_ket'] = NotificationReadService.sanitize_notification_link(tb.lien_ket, tb.tieu_de)
        payload['da_doc'] = ThongBaoDaDoc.objects.filter(thong_bao=tb, nguoi_dung=user).exists() if user else False
        return JsonResponse({'thanh_cong': True, 'du_lieu': payload})
    if request.method == 'DELETE':
        user_id = request.session.get('user_id')
        user = NguoiDung.objects.filter(pk=user_id).first() if user_id else None
        tb = ThongBao.objects.filter(pk=thong_bao_id).first()
        if tb and user and user.vai_tro != 'VAN_THU' and tb.nguoi_gui_id != user.pk and tb.nguoi_nhan_id != user.pk:
            return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không có quyền xóa thông báo này.'}, status=403)
        ThongBao.objects.filter(pk=thong_bao_id).delete()
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã xóa thông báo.'})
    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)
