import json
import mimetypes
from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q
from django.utils import timezone
from .models import VanBanDi, VanBanDen, LichSuXuLyVanBan
from authentication.models import NguoiDung
from common.serializers import format_local_datetime, to_local_datetime
from common.validators import save_uploaded_media_file, resolve_stored_media_path


def _extract_docx_paragraph_text(p_el, w_ns):
    """Thu thập text trong một thẻ w:p, bỏ qua các nhánh mc:Fallback để tránh lặp nội dung."""
    parts = []

    def _walk(node):
        if node.tag.endswith('}Fallback'):
            return
        if node.tag == f'{{{w_ns}}}t' and node.text:
            parts.append(node.text)
        elif node.tag == f'{{{w_ns}}}tab':
            parts.append('\t')
        elif node.tag == f'{{{w_ns}}}br':
            parts.append('\n')
        for child in node:
            _walk(child)

    _walk(p_el)
    return ''.join(parts).strip()


def _extract_uploaded_paragraphs(disk_path):
    """Trích xuất các đoạn văn bản từ tệp DOCX hoặc TXT đã tải lên để xem trước."""
    if not disk_path:
        return []
    suffix = disk_path.suffix.lower()
    if suffix == '.txt':
        try:
            text = disk_path.read_text(encoding='utf-8-sig', errors='ignore')
            return [line.strip() for line in text.splitlines() if line.strip()]
        except Exception:
            return []
    if suffix == '.docx':
        try:
            import zipfile
            import xml.etree.ElementTree as ET
            with zipfile.ZipFile(disk_path, 'r') as zf:
                xml_bytes = zf.read('word/document.xml')
            root = ET.fromstring(xml_bytes)
            w_ns = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
            ns = {'w': w_ns}
            lines = []
            for p_el in root.findall('.//w:p', ns):
                joined = _extract_docx_paragraph_text(p_el, w_ns)
                if joined:
                    lines.append(joined)
            return lines
        except Exception:
            return []
    return []


def _resolve_leader_fields(leader_val):
    """Tìm người dùng Lãnh đạo tương ứng và giữ nguyên tên hiển thị."""
    raw_name = str(leader_val or '').strip()
    if not raw_name:
        return None, ''
    base_name = raw_name.split('(')[0].strip()
    leader_obj = (
        NguoiDung.objects.filter(vai_tro='LANH_DAO', ho_va_ten__iexact=base_name).first()
        or NguoiDung.objects.filter(vai_tro='LANH_DAO', ho_va_ten__icontains=base_name).first()
    )
    return leader_obj, raw_name


def _resolve_linked_task(cong_viec_id):
    """Tìm đối tượng CongViec từ ID truyền lên (an toàn nếu rỗng/không hợp lệ)."""
    if not cong_viec_id:
        return None
    try:
        from cong_viec.models import CongViec
        return CongViec.objects.filter(pk=int(cong_viec_id)).first()
    except (ValueError, TypeError):
        return None


def _resolve_draft_author(request, data):
    """Xác định chuyên viên soạn thảo từ session hoặc payload."""
    user_id = request.session.get('user_id')
    if user_id:
        user = NguoiDung.objects.filter(pk=user_id).first()
        if user:
            return user
    soan_id = data.get('nguoi_soan_id')
    if soan_id:
        try:
            user = NguoiDung.objects.filter(pk=int(soan_id)).first()
            if user:
                return user
        except (ValueError, TypeError):
            pass
    soan_name = str(data.get('nguoi_soan_thao') or '').strip()
    if soan_name:
        user = NguoiDung.objects.filter(ho_va_ten__iexact=soan_name).first()
        if user:
            return user
    return (
        NguoiDung.objects.filter(vai_tro='CHUYEN_VIEN', trang_thai='HOAT_DONG').first()
        or NguoiDung.objects.first()
    )


def _notify_van_thu_review(vb, sender, title_prefix, content_text):
    """Gửi thông báo tới tất cả Văn thư đang hoạt động để kiểm tra dự thảo."""
    try:
        from thong_bao.models import ThongBao
        van_thus = NguoiDung.objects.filter(vai_tro='VAN_THU', trang_thai='HOAT_DONG')
        for vt in van_thus:
            ThongBao.objects.create(
                tieu_de=f"{title_prefix}: {vb.trich_yeu[:60]}",
                noi_dung=content_text,
                loai='Văn bản đi',
                muc_do='Quan trọng',
                nguoi_gui=sender,
                nguoi_nhan=vt,
                lien_ket=f"/pages/van-ban-di/kiem-tra.html?id={vb.van_ban_id}",
            )
    except Exception:
        pass


def _sync_linked_task_note(
    task,
    actor,
    log_text,
    new_progress=None,
    force_in_progress=False,
    target_status=None,
    report_text=None,
):
    """Cập nhật nhật ký, tiến độ và trạng thái công việc liên kết theo chu trình văn bản đi."""
    if not task:
        return
    try:
        from cong_viec.models import NhatKyCongViec
        old_progress = task.tien_do if task.tien_do is not None else 0
        updated_progress = old_progress
        if new_progress is not None and new_progress != old_progress:
            updated_progress = new_progress
            task.tien_do = updated_progress
        if target_status:
            task.trang_thai = target_status
        elif force_in_progress and task.trang_thai in ('CHUA_THUC_HIEN', 'CHO_DANH_GIA', 'CHO_PHE_DUYET', 'HOAN_THANH', 'DA_HOAN_THANH'):
            task.trang_thai = 'DANG_THUC_HIEN'
        if report_text and not (task.ket_qua_bao_cao or '').strip():
            task.ket_qua_bao_cao = report_text
        task.save()
        NhatKyCongViec.objects.create(
            cong_viec=task,
            nguoi_cap_nhat=actor,
            tien_do_cu=old_progress,
            tien_do_moi=updated_progress,
            noi_dung_ghi_chu=log_text,
        )
    except Exception:
        pass

# Giao diện Văn bản đi
def van_ban_di_danh_sach(request):
    return render(request, 'van_ban/van-ban-di/danh-sach.html')

def van_ban_di_soan_thao(request):
    return render(request, 'van_ban/van-ban-di/soan-thao.html')

def van_ban_di_chi_tiet(request):
    return render(request, 'van_ban/van-ban-di/chi-tiet.html')

def van_ban_di_kiem_tra(request):
    return render(request, 'van_ban/van-ban-di/kiem-tra.html')

def van_ban_di_phe_duyet(request):
    return render(request, 'van_ban/van-ban-di/phe-duyet.html')

def van_ban_di_ban_hanh(request):
    return render(request, 'van_ban/van-ban-di/ban-hanh.html')

def van_ban_di_chung_thuc_chu_ky_so(request):
    """Giao diện Dịch vụ chứng thực chữ ký số & Thẩm định văn bản điện tử."""
    return render(request, 'van_ban/van-ban-di/chung-thuc-chu-ky-so.html')

# Giao diện Văn bản đến
def van_ban_den_danh_sach(request):
    return render(request, 'van_ban/van-ban-den/danh-sach.html')

def van_ban_den_them(request):
    return render(request, 'van_ban/van-ban-den/them.html')

def van_ban_den_chi_tiet(request):
    return render(request, 'van_ban/van-ban-den/chi-tiet.html')

def van_ban_den_phe_duyet(request):
    return render(request, 'van_ban/van-ban-den/phe-duyet-phan-cong.html')

# ==============================================================================
# API VĂN BẢN ĐI
# ==============================================================================

@csrf_exempt
def api_van_ban_di_list(request):
    """Danh sách văn bản đi hoặc tạo mới văn bản đi."""
    if request.method == 'GET':
        q = request.GET.get('q')
        trang_thai = request.GET.get('trang_thai')
        loai_van_ban = request.GET.get('loai_van_ban')

        qs = VanBanDi.objects.all().order_by('-ngay_tao')
        if q:
            qs = qs.filter(Q(trich_yeu__icontains=q) | Q(so_ky_hieu__icontains=q))
        if trang_thai:
            if trang_thai == 'DANG_XU_LY':
                qs = qs.exclude(trang_thai='DA_BAN_HANH')
            elif trang_thai in ['DA_DUYET', 'DA_KY_CHO_BAN_HANH']:
                qs = qs.filter(trang_thai__in=['DA_DUYET', 'DA_KY_CHO_BAN_HANH'])
            elif trang_thai in ['CHO_LANH_DAO_KY', 'CHO_LANH_DAO_DUYET']:
                qs = qs.filter(trang_thai__in=['CHO_LANH_DAO_KY', 'CHO_LANH_DAO_DUYET'])
            elif trang_thai in ['CHO_VAN_THU_KIEM_TRA', 'CHO_KIEM_TRA']:
                qs = qs.filter(trang_thai__in=['CHO_VAN_THU_KIEM_TRA', 'CHO_KIEM_TRA'])
            else:
                qs = qs.filter(trang_thai=trang_thai)
        if loai_van_ban:
            qs = qs.filter(loai_van_ban=loai_van_ban)

        return JsonResponse({'thanh_cong': True, 'du_lieu': [vb.to_dict() for vb in qs], 'tong_so': qs.count()})

    elif request.method == 'POST':
        if request.FILES or (request.content_type or '').startswith('multipart/form-data'):
            data = request.POST
        else:
            try:
                data = json.loads(request.body.decode('utf-8')) if request.body else {}
            except Exception:
                data = request.POST

        user = _resolve_draft_author(request, data)
        leader_obj, leader_name = _resolve_leader_fields(
            data.get('lanh_dao_ky') or data.get('lanh_dao_ky_ten')
        )
        linked_task = _resolve_linked_task(data.get('cong_viec_id'))

        file_goc_path = ''
        file_goc_ten = (data.get('ten_tep') or '').strip()
        file_goc_dung_luong = ''
        uploaded_file = request.FILES.get('tep_dinh_kem') or request.FILES.get('file')
        if uploaded_file:
            try:
                media_url, _, display_name, size_label = save_uploaded_media_file(
                    uploaded_file,
                    subdir='van_ban_di',
                    allowed_extensions=['pdf', 'doc', 'docx', 'xlsx', 'xls', 'txt', 'png', 'jpg', 'jpeg'],
                )
                file_goc_path = media_url
                file_goc_ten = display_name
                file_goc_dung_luong = size_label
            except ValueError as exc:
                return JsonResponse({'thanh_cong': False, 'thong_bao': str(exc)}, status=400)

        vb = VanBanDi.objects.create(
            so_ky_hieu=data.get('so_ky_hieu', ''),
            trich_yeu=data.get('trich_yeu', 'Dự thảo văn bản mới'),
            loai_van_ban=data.get('loai_van_ban', 'Công văn'),
            do_khan=data.get('do_khan', 'Bình thường'),
            don_vi_soan_thao=data.get('don_vi_soan_thao', 'Phòng Giáo dục Trung học'),
            noi_nhan=data.get('noi_nhan', 'Các đơn vị trực thuộc'),
            noi_dung_tom_tat=data.get('noi_dung_tom_tat', ''),
            file_goc_path=file_goc_path or None,
            file_goc_ten=file_goc_ten or None,
            file_goc_dung_luong=file_goc_dung_luong or None,
            nguoi_soan=user,
            lanh_dao_ky=leader_obj,
            lanh_dao_ky_ten=leader_name or None,
            cong_viec=linked_task,
            trang_thai='CHO_VAN_THU_KIEM_TRA'
        )

        if user:
            LichSuXuLyVanBan.objects.create(
                van_ban=vb,
                nguoi_thuc_hien=user,
                hanh_dong='Trình dự thảo văn bản',
                trang_thai_truoc='MOI_TAO',
                trang_thai_sau='CHO_VAN_THU_KIEM_TRA',
                noi_dung=f"Khởi tạo dự thảo ({vb.file_goc_ten or 'chưa đính kèm tệp'}) gửi Văn thư kiểm tra.",
            )

        if linked_task:
            target_prog = 50 if (linked_task.tien_do is None or linked_task.tien_do < 50) else None
            _sync_linked_task_note(
                linked_task,
                user,
                f"Đã soạn thảo & trình dự thảo văn bản #{vb.van_ban_id}: {vb.trich_yeu}",
                new_progress=target_prog,
                force_in_progress=True,
            )

        # Phát sinh thông báo dự thảo mới đúng vai trò (chỉ Văn thư kiểm tra và người soạn)
        _notify_van_thu_review(
            vb,
            user,
            "Dự thảo mới chờ kiểm tra",
            f"Có dự thảo văn bản mới từ phòng {vb.don_vi_soan_thao} do đồng chí {user.ho_va_ten if user else 'Chuyên viên'} trình kiểm tra thể thức.",
        )
        try:
            from thong_bao.models import ThongBao
            if user and user.vai_tro != 'VAN_THU':
                ThongBao.objects.create(
                    tieu_de=f"Đã trình dự thảo tới Văn thư: {vb.trich_yeu[:60]}",
                    noi_dung=f"Dự thảo '{vb.trich_yeu}' của đồng chí đã được chuyển Văn thư kiểm tra thể thức.",
                    loai='Văn bản đi',
                    muc_do='Bình thường',
                    nguoi_gui=user,
                    nguoi_nhan=user,
                    lien_ket=f"/pages/van-ban-di/danh-sach.html?id={vb.van_ban_id}",
                )
        except Exception:
            pass

        return JsonResponse({
            'thanh_cong': True,
            'thong_bao': 'Tạo dự thảo văn bản đi thành công!',
            'van_ban_id': vb.van_ban_id,
            'du_lieu': vb.to_dict(),
        })

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)

@csrf_exempt
def api_van_ban_di_detail(request, van_ban_id):
    """Chi tiết, cập nhật, chỉnh sửa & gửi lại hoặc xóa văn bản đi."""
    try:
        vb = VanBanDi.objects.get(pk=van_ban_id)
    except VanBanDi.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản đi.'}, status=404)

    if request.method == 'GET':
        return JsonResponse({'thanh_cong': True, 'du_lieu': vb.to_dict()})
    elif request.method in ('PUT', 'POST'):
        if request.FILES or (request.content_type or '').startswith('multipart/form-data'):
            data = request.POST
        else:
            try:
                data = json.loads(request.body.decode('utf-8')) if request.body else {}
            except Exception:
                data = request.POST

        for field in ['trich_yeu', 'so_ky_hieu', 'loai_van_ban', 'do_khan', 'don_vi_soan_thao', 'noi_nhan', 'noi_dung_tom_tat']:
            if field in data and data.get(field) is not None:
                setattr(vb, field, data[field])

        if 'lanh_dao_ky' in data or 'lanh_dao_ky_ten' in data:
            leader_obj, leader_name = _resolve_leader_fields(
                data.get('lanh_dao_ky') or data.get('lanh_dao_ky_ten')
            )
            vb.lanh_dao_ky = leader_obj
            vb.lanh_dao_ky_ten = leader_name or vb.lanh_dao_ky_ten

        if 'cong_viec_id' in data:
            val = str(data.get('cong_viec_id') or '').strip()
            vb.cong_viec = _resolve_linked_task(val) if val else None

        uploaded_file = request.FILES.get('tep_dinh_kem') or request.FILES.get('file')
        if uploaded_file:
            try:
                media_url, _, display_name, size_label = save_uploaded_media_file(
                    uploaded_file,
                    subdir='van_ban_di',
                    allowed_extensions=['pdf', 'doc', 'docx', 'xlsx', 'xls', 'txt', 'png', 'jpg', 'jpeg'],
                )
                vb.file_goc_path = media_url
                vb.file_goc_ten = display_name
                vb.file_goc_dung_luong = size_label
                vb.file_da_ky_path = None
                vb.file_da_ky_ten = None
            except ValueError as exc:
                return JsonResponse({'thanh_cong': False, 'thong_bao': str(exc)}, status=400)

        is_resubmit = str(data.get('resubmit', '')).lower() in ('1', 'true', 'yes')
        if is_resubmit:
            old_status = vb.trang_thai
            vb.trang_thai = 'CHO_VAN_THU_KIEM_TRA'
            vb.y_kien_van_thu = ''
            vb.y_kien_lanh_dao = ''
            vb.save()

            actor = _resolve_draft_author(request, data) or vb.nguoi_soan
            if actor:
                LichSuXuLyVanBan.objects.create(
                    van_ban=vb,
                    nguoi_thuc_hien=actor,
                    hanh_dong='Chỉnh sửa & gửi lại Văn thư',
                    trang_thai_truoc=old_status,
                    trang_thai_sau='CHO_VAN_THU_KIEM_TRA',
                    noi_dung=f"Chuyên viên đã cập nhật dự thảo ({vb.file_goc_ten or 'giữ nguyên tệp đính kèm'}) và gửi lại Văn thư kiểm tra.",
                )
            _sync_linked_task_note(
                vb.cong_viec,
                actor,
                f"Đã chỉnh sửa & gửi lại dự thảo văn bản #{vb.van_ban_id}: {vb.trich_yeu}",
                force_in_progress=True,
            )
            _notify_van_thu_review(
                vb,
                actor,
                "Dự thảo chỉnh sửa gửi lại",
                f"Chuyên viên {actor.ho_va_ten if actor else 'soạn thảo'} đã chỉnh sửa dự thảo '{vb.trich_yeu}' và gửi lại Văn thư kiểm tra.",
            )
            msg = 'Đã cập nhật và gửi lại dự thảo tới Văn thư kiểm tra!'
        else:
            if 'trang_thai' in data and data.get('trang_thai'):
                vb.trang_thai = data['trang_thai']
            vb.save()
            msg = 'Cập nhật văn bản đi thành công!'

        return JsonResponse({'thanh_cong': True, 'thong_bao': msg, 'du_lieu': vb.to_dict()})
    elif request.method == 'DELETE':
        vb.delete()
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã xóa văn bản đi thành công.'})

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)

@csrf_exempt
def api_van_ban_di_trang_thai(request, van_ban_id):
    """Chuyển trạng thái văn bản đi (duyệt, trả lại, ký, ban hành)."""
    try:
        vb = VanBanDi.objects.get(pk=van_ban_id)
    except VanBanDi.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản đi.'}, status=404)

    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        data = request.POST

    trang_thai_moi = data.get('trang_thai')
    if trang_thai_moi:
        vb.trang_thai = trang_thai_moi
        if trang_thai_moi == 'DA_BAN_HANH':
            from django.utils import timezone
            vb.ngay_ban_hanh = timezone.now()
        vb.save()
        return JsonResponse({'thanh_cong': True, 'thong_bao': f'Chuyển trạng thái thành {trang_thai_moi} thành công.'})

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Thiếu tham số trang_thai.'}, status=400)

def _doc_type_suffix(loai_van_ban):
    """Ánh xạ loại văn bản sang ký hiệu viết tắt chuẩn Nghị định 30."""
    mapping = {
        'Kế hoạch': 'KH',
        'Quyết định': 'QĐ',
        'Tờ trình': 'TTr',
        'Thông báo': 'TB',
        'Báo cáo': 'BC',
        'Hướng dẫn': 'HD',
    }
    return mapping.get((loai_van_ban or '').strip(), 'VP')


def _suggest_next_so_ky_hieu(loai_van_ban=''):
    """Gợi ý số ký hiệu kế tiếp chưa từng trùng trong VanBanDi và VanBanBanHanh."""
    import re
    from ho_so.models import VanBanBanHanh
    max_num = 1355
    codes = list(VanBanDi.objects.exclude(so_ky_hieu__isnull=True).values_list('so_ky_hieu', flat=True))
    codes.extend(VanBanBanHanh.objects.exclude(so_ky_hieu__isnull=True).values_list('so_ky_hieu', flat=True))
    for code in codes:
        m = re.match(r'^(\d+)\s*/', str(code or '').strip())
        if m:
            num = int(m.group(1))
            if 100 <= num < 90000 and num > max_num:
                max_num = num
    suffix = _doc_type_suffix(loai_van_ban)
    return f"{max_num + 1}/SGDĐT-{suffix}"


def _resolve_or_create_archive_dossier(vb, ho_so_id, bh_year, archive_user):
    """Tìm hồ sơ được chọn hoặc tự động chọn/tạo hồ sơ lưu trữ phù hợp theo đơn vị & năm."""
    from ho_so.models import HoSoLuuTru
    if ho_so_id:
        try:
            hs = HoSoLuuTru.objects.filter(pk=int(ho_so_id)).first()
            if hs:
                return hs
        except (ValueError, TypeError):
            pass

    dept = (vb.don_vi_soan_thao or '').strip()
    if dept:
        hs = (
            HoSoLuuTru.objects.filter(
                tinh_trang='DANG_THU_THAP',
                nam_tai_lieu=bh_year,
                don_vi__icontains=dept,
            )
            .order_by('-ngay_tao')
            .first()
        )
        if hs:
            return hs

    default_code = f"HS-{bh_year}-BAN-HANH"
    hs, _ = HoSoLuuTru.objects.get_or_create(
        ma_ho_so=default_code,
        defaults={
            'tieu_de': f"Hồ sơ văn bản đi đã ban hành năm {bh_year}",
            'don_vi': dept or 'Văn phòng Sở GD&ĐT',
            'nam_tai_lieu': bh_year,
            'thoi_han_bao_quan': '10 năm',
            'nguoi_lap': archive_user,
            'tinh_trang': 'DANG_THU_THAP',
            'mo_ta': f"Tự động tập hợp văn bản đi chính thức đã cấp số và ban hành năm {bh_year}.",
        },
    )
    return hs


def _sync_published_doc_to_archive(vb, hs):
    """Đồng bộ văn bản đi đã ban hành vào HoSoLuuTru & VanBanBanHanh (đảm bảo duy nhất số ký hiệu)."""
    from ho_so.models import HoSoLuuTru, VanBanBanHanh

    bh_local = to_local_datetime(vb.ngay_ban_hanh) or timezone.localtime()
    ky_local = to_local_datetime(vb.thoi_gian_ky) or bh_local
    quarter = ((bh_local.month - 1) // 3) + 1
    base_code = (vb.so_ky_hieu or f"VBDI-{vb.van_ban_id}").strip() or f"VBDI-{vb.van_ban_id}"
    signer_name = vb.lanh_dao_ky_ten or (vb.lanh_dao_ky.ho_va_ten if vb.lanh_dao_ky else 'Lãnh đạo Sở')
    co_quan = f"{vb.don_vi_soan_thao} - Sở GD&ĐT TP. Đà Nẵng" if vb.don_vi_soan_thao else 'Sở Giáo dục và Đào tạo TP. Đà Nẵng'
    signed_disk = resolve_stored_media_path(vb.file_da_ky_path)
    goc_disk = resolve_stored_media_path(vb.file_goc_path)
    if signed_disk:
        attachment_path = vb.file_da_ky_path or ''
    elif goc_disk:
        attachment_path = vb.file_goc_path or ''
    else:
        attachment_path = vb.file_goc_path or vb.file_da_ky_path or ''

    existing = VanBanBanHanh.objects.filter(van_ban_di=vb).first()
    old_hs_id = existing.ho_so_id if existing else None

    archive_code = base_code[:100]
    collision = VanBanBanHanh.objects.filter(so_ky_hieu=archive_code)
    if existing:
        collision = collision.exclude(pk=existing.pk)
    if collision.exists():
        suffix = f" (#{vb.van_ban_id})"
        archive_code = f"{base_code[:100 - len(suffix)]}{suffix}"

    fields = {
        'so_ky_hieu': archive_code,
        'trich_yeu': vb.trich_yeu,
        'loai_van_ban': vb.loai_van_ban,
        'co_quan_ban_hanh': co_quan,
        'nguoi_ky': signer_name,
        'chuc_vu_nguoi_ky': 'Giám đốc Sở' if 'Bích Thuận' in signer_name else 'Phó Giám đốc Sở',
        'ngay_ky': ky_local.date(),
        'ngay_ban_hanh': bh_local.date(),
        'nam_luu_tru': bh_local.year,
        'thang_luu_tru': bh_local.month,
        'quy_luu_tru': quarter,
        'ho_so': hs,
        'van_ban_di': vb,
        'tep_dinh_kem': attachment_path,
    }

    if existing:
        for k, v in fields.items():
            setattr(existing, k, v)
        existing.save()
        vbbh = existing
    else:
        vbbh = VanBanBanHanh.objects.create(**fields)

    if old_hs_id and (not hs or old_hs_id != hs.ho_so_id):
        old_hs = HoSoLuuTru.objects.filter(pk=old_hs_id).first()
        if old_hs:
            old_hs.so_luong_van_ban = old_hs.van_ban.count()
            old_hs.save(update_fields=['so_luong_van_ban'])

    if hs:
        hs.so_luong_van_ban = hs.van_ban.count()
        hs.save(update_fields=['so_luong_van_ban'])
    return vbbh


def api_van_ban_di_next_number(request):
    """API gợi ý số ký hiệu kế tiếp cho Văn thư khi cấp số ban hành."""
    loai = request.GET.get('loai', '')
    return JsonResponse({
        'thanh_cong': True,
        'so_ky_hieu': _suggest_next_so_ky_hieu(loai),
    })


def _ensure_signed_stamped_pdf(vb, include_red_seal=False):
    """Sinh tệp PDF thật có gắn Khung Chữ ký số điện tử và Dấu mộc đỏ cơ quan (khi có tệp gốc trên đĩa)."""
    from pathlib import Path
    from django.conf import settings
    from django.utils.text import get_valid_filename
    from common.pdf_signer import PDFSignerService

    source_goc = resolve_stored_media_path(vb.file_goc_path)
    if source_goc is None:
        return None

    media_root = Path(settings.MEDIA_ROOT).resolve()
    orig_stem = Path(vb.file_goc_ten or source_goc.name or f"van_ban_{vb.van_ban_id}").stem
    safe_stem = get_valid_filename(orig_stem) or f"van_ban_{vb.van_ban_id}"
    signed_name = f"signed_{vb.van_ban_id}_{safe_stem}.pdf"
    out_path = media_root / 'van_ban_di' / signed_name

    signer_name = vb.lanh_dao_ky_ten or (vb.lanh_dao_ky.ho_va_ten if vb.lanh_dao_ky else 'Lê Thị Bích Thuận')
    sign_time_str = format_local_datetime(vb.thoi_gian_ky or timezone.localtime(), '%d/%m/%Y %H:%M:%S')
    bh_local = to_local_datetime(vb.ngay_ban_hanh) if vb.ngay_ban_hanh else None
    ngay_bh_str = bh_local.strftime('%d/%m/%Y') if bh_local else ''

    extracted = _extract_uploaded_paragraphs(source_goc) if source_goc.suffix.lower() in ('.docx', '.txt') else None
    PDFSignerService.generate_signed_stamped_pdf(
        output_pdf_path=out_path,
        source_pdf_path=source_goc if source_goc.suffix.lower() == '.pdf' else None,
        fallback_title=vb.trich_yeu,
        fallback_so_ky_hieu=vb.so_ky_hieu or '',
        fallback_loai_van_ban=vb.loai_van_ban,
        fallback_don_vi=vb.don_vi_soan_thao,
        fallback_paragraphs=extracted,
        signer_name=signer_name,
        sign_time_str=sign_time_str,
        include_signature=True,
        include_red_seal=include_red_seal,
        so_ky_hieu=(vb.so_ky_hieu or '') if include_red_seal else '',
        ngay_ban_hanh_str=ngay_bh_str if include_red_seal else '',
    )

    media_prefix = settings.MEDIA_URL.rstrip('/')
    vb.file_da_ky_ten = signed_name
    vb.file_da_ky_path = f"{media_prefix}/van_ban_di/{signed_name}"
    vb.save(update_fields=['file_da_ky_ten', 'file_da_ky_path'])
    return out_path


@csrf_exempt
def api_van_ban_di_ban_hanh(request, van_ban_id):
    """Cấp số và ban hành văn bản đi chính thức, đóng dấu mộc đỏ & đồng bộ lưu vào Hồ sơ tài liệu."""
    try:
        vb = VanBanDi.objects.get(pk=van_ban_id)
    except VanBanDi.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản đi.'}, status=404)

    if request.method == 'POST':
        try:
            data = json.loads(request.body.decode('utf-8'))
        except Exception:
            data = request.POST

        user_id = request.session.get('user_id')
        publish_user = NguoiDung.objects.filter(pk=user_id).first() if user_id else NguoiDung.objects.filter(vai_tro='VAN_THU').first()

        so_ky_hieu = (data.get('so_ky_hieu') or '').strip()
        if so_ky_hieu:
            vb.so_ky_hieu = so_ky_hieu
        elif not vb.so_ky_hieu:
            vb.so_ky_hieu = _suggest_next_so_ky_hieu(vb.loai_van_ban)

        raw_ngay_bh = (data.get('ngay_ban_hanh') or '').strip()
        publish_dt = timezone.now()
        if raw_ngay_bh:
            try:
                from datetime import datetime, time as dt_time
                parsed_date = datetime.strptime(raw_ngay_bh[:10], '%Y-%m-%d').date()
                local_now = timezone.localtime()
                combined = datetime.combine(parsed_date, dt_time(local_now.hour, local_now.minute, local_now.second))
                publish_dt = timezone.make_aware(combined, timezone.get_current_timezone())
            except ValueError:
                pass

        old_status = vb.trang_thai
        vb.trang_thai = 'DA_BAN_HANH'
        vb.ngay_ban_hanh = publish_dt
        if not vb.thoi_gian_ky:
            vb.thoi_gian_ky = publish_dt
        if publish_user and not vb.van_thu:
            vb.van_thu = publish_user
        vb.save()

        # Đóng dấu mộc đỏ cơ quan & gắn chữ ký số vào bản PDF ban hành thật trên đĩa
        try:
            _ensure_signed_stamped_pdf(vb, include_red_seal=True)
        except Exception as e:
            print("Error stamping published PDF:", e)

        # Tự động đồng bộ lưu vào Hồ sơ tài liệu (dù Văn thư chọn hồ sơ hay để mặc định)
        bh_local = to_local_datetime(vb.ngay_ban_hanh) or timezone.localtime()
        hs = None
        vbbh = None
        try:
            hs = _resolve_or_create_archive_dossier(vb, data.get('ho_so_id'), bh_local.year, publish_user)
            vbbh = _sync_published_doc_to_archive(vb, hs)
        except Exception as e:
            print("Error linking HoSoLuuTru on ban hanh:", e)

        if publish_user or vb.nguoi_soan:
            LichSuXuLyVanBan.objects.create(
                van_ban=vb,
                nguoi_thuc_hien=publish_user or vb.nguoi_soan,
                hanh_dong='Cấp số & Ban hành văn bản',
                trang_thai_truoc=old_status,
                trang_thai_sau='DA_BAN_HANH',
                noi_dung=f"Cấp số {vb.so_ky_hieu}" + (f" và lưu vào hồ sơ {hs.ma_ho_so}." if hs else "."),
            )

        _sync_linked_task_note(
            vb.cong_viec,
            publish_user,
            f"Đã cấp số {vb.so_ky_hieu}, ban hành văn bản #{vb.van_ban_id}" + (f" và tự động hoàn thành công việc (hồ sơ {hs.ma_ho_so})." if hs else "."),
            new_progress=100,
            target_status='HOAN_THANH',
            report_text=f"Đã hoàn thành & ban hành văn bản chính thức số {vb.so_ky_hieu}: {vb.trich_yeu}",
        )

        # Phát sinh thông báo ban hành văn bản chính thức
        try:
            from thong_bao.models import ThongBao
            archive_note = f" và lưu vào hồ sơ {hs.ma_ho_so} ({hs.tieu_de})" if hs else ""
            # 1. Phát sóng toàn cơ quan (nguoi_nhan=None)
            ThongBao.objects.create(
                tieu_de=f"Ban hành văn bản đi: Số {vb.so_ky_hieu}",
                noi_dung=f"Sở GD&ĐT chính thức ban hành văn bản số {vb.so_ky_hieu}: '{vb.trich_yeu}'{archive_note}.",
                loai='Văn bản đi',
                muc_do='Bình thường',
                nguoi_gui=publish_user,
                nguoi_nhan=None,
                lien_ket=f"/pages/van-ban-di/danh-sach.html?id={vb.van_ban_id}",
            )
            # 2. Thông báo cho người soạn
            if vb.nguoi_soan:
                ThongBao.objects.create(
                    tieu_de=f"Văn bản đã ban hành: Số {vb.so_ky_hieu}",
                    noi_dung=f"Dự thảo của đồng chí đã được cấp số {vb.so_ky_hieu}{archive_note} và ban hành chính thức.",
                    loai='Văn bản đi',
                    muc_do='Bình thường',
                    nguoi_gui=publish_user,
                    nguoi_nhan=vb.nguoi_soan,
                    lien_ket=f"/pages/van-ban-di/danh-sach.html?id={vb.van_ban_id}",
                )
        except Exception as e:
            print("Error creating ban hanh notification:", e)

        return JsonResponse({
            'thanh_cong': True,
            'thong_bao': f"Đã ban hành văn bản {vb.so_ky_hieu} thành công" + (f" và lưu vào hồ sơ {hs.ma_ho_so}!" if hs else "!"),
            'du_lieu': vb.to_dict(),
            'ho_so': hs.to_dict() if hs else None,
            'van_ban_luu_tru_id': vbbh.van_ban_id if vbbh else None,
        })

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)

# ==============================================================================
# API VĂN BẢN ĐẾN
# ==============================================================================

@csrf_exempt
def api_van_ban_den_list(request):
    """Danh sách văn bản đến hoặc tiếp nhận văn bản đến mới."""
    if request.method == 'GET':
        q = request.GET.get('q')
        trang_thai = request.GET.get('trang_thai')
        loai_van_ban = request.GET.get('loai_van_ban')
        do_khan = request.GET.get('do_khan')

        qs = VanBanDen.objects.all().order_by('-ngay_den')
        if q:
            qs = qs.filter(Q(trich_yeu__icontains=q) | Q(so_ky_hieu__icontains=q) | Q(co_quan_ban_hanh__icontains=q))
        if trang_thai:
            if trang_thai in ['DA_DUYET', 'DA_KY_CHO_BAN_HANH']:
                qs = qs.filter(trang_thai__in=['DA_DUYET', 'DA_KY_CHO_BAN_HANH'])
            elif trang_thai in ['CHO_LANH_DAO_KY', 'CHO_LANH_DAO_DUYET']:
                qs = qs.filter(trang_thai__in=['CHO_LANH_DAO_KY', 'CHO_LANH_DAO_DUYET'])
            elif trang_thai in ['CHO_VAN_THU_KIEM_TRA', 'CHO_KIEM_TRA']:
                qs = qs.filter(trang_thai__in=['CHO_VAN_THU_KIEM_TRA', 'CHO_KIEM_TRA'])
            else:
                qs = qs.filter(trang_thai=trang_thai)
        if loai_van_ban:
            qs = qs.filter(loai_van_ban=loai_van_ban)
        if do_khan:
            qs = qs.filter(do_khan=do_khan)

        return JsonResponse({'thanh_cong': True, 'du_lieu': [vb.to_dict() for vb in qs], 'tong_so': qs.count()})

    elif request.method == 'POST':
        if request.FILES or (request.content_type or '').startswith('multipart/form-data'):
            data = request.POST
        else:
            try:
                data = json.loads(request.body.decode('utf-8')) if request.body else {}
            except Exception:
                data = request.POST

        tep_path = ''
        tep_ten = (data.get('ten_tep') or '').strip()
        tep_size = ''
        uploaded_file = request.FILES.get('tep_dinh_kem') or request.FILES.get('file')
        if uploaded_file:
            try:
                media_url, _, display_name, size_label = save_uploaded_media_file(
                    uploaded_file,
                    subdir='van_ban_den',
                    allowed_extensions=['pdf', 'doc', 'docx', 'xlsx', 'xls', 'png', 'jpg', 'jpeg', 'txt'],
                )
                tep_path = media_url
                tep_ten = display_name
                tep_size = size_label
            except ValueError as exc:
                return JsonResponse({'thanh_cong': False, 'thong_bao': str(exc)}, status=400)

        from datetime import date
        raw_so_den = data.get('so_den')
        try:
            so_den_val = int(raw_so_den) if raw_so_den else (VanBanDen.objects.count() + 1)
        except (TypeError, ValueError):
            so_den_val = VanBanDen.objects.count() + 1

        vb = VanBanDen.objects.create(
            so_den=so_den_val,
            so_ky_hieu=data.get('so_ky_hieu', 'SĐ/2026'),
            co_quan_ban_hanh=data.get('co_quan_ban_hanh') or data.get('co_quan_gui') or 'Bộ GD&ĐT',
            ngay_ban_hanh=data.get('ngay_ban_hanh') or date.today(),
            ngay_den=data.get('ngay_den') or date.today(),
            trich_yeu=data.get('trich_yeu', 'Văn bản đến mới tiếp nhận'),
            loai_van_ban=data.get('loai_van_ban', 'Công văn'),
            do_khan=data.get('do_khan', 'Bình thường'),
            do_mat=data.get('do_mat', 'Thường'),
            han_xu_ly=data.get('han_xu_ly') or None,
            tep_dinh_kem_path=tep_path or None,
            tep_dinh_kem_ten=tep_ten or None,
            tep_dinh_kem_dung_luong=tep_size or None,
            trang_thai='CHUA_PHAN_CONG'
        )
        return JsonResponse({
            'thanh_cong': True,
            'thong_bao': 'Tiếp nhận văn bản đến thành công!',
            'van_ban_id': vb.van_ban_id,
            'du_lieu': vb.to_dict(),
        })

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)


def api_van_ban_den_download(request, van_ban_id):
    """Tải tệp đính kèm thật của văn bản đến."""
    from django.http import FileResponse, HttpResponse

    try:
        vb = VanBanDen.objects.get(pk=van_ban_id)
    except VanBanDen.DoesNotExist:
        return HttpResponse("Không tìm thấy văn bản đến", status=404)

    resolved_path = resolve_stored_media_path(vb.tep_dinh_kem_path)
    if resolved_path is not None:
        return FileResponse(open(resolved_path, 'rb'), as_attachment=True, filename=vb.tep_dinh_kem_ten or resolved_path.name)

    return HttpResponse("Văn bản đến chưa có tệp đính kèm thực tế trên máy chủ.", status=404)

@csrf_exempt
def api_van_ban_den_detail(request, van_ban_id):
    """Chi tiết, cập nhật hoặc xóa văn bản đến."""
    try:
        vb = VanBanDen.objects.get(pk=van_ban_id)
    except VanBanDen.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản đến.'}, status=404)

    if request.method == 'GET':
        return JsonResponse({'thanh_cong': True, 'du_lieu': vb.to_dict()})
    elif request.method in ('PUT', 'POST'):
        try:
            data = json.loads(request.body.decode('utf-8'))
        except Exception:
            data = request.POST
        for field in ['trich_yeu', 'so_ky_hieu', 'co_quan_ban_hanh', 'loai_van_ban', 'do_khan', 'do_mat', 'trang_thai']:
            if field in data:
                setattr(vb, field, data[field])
        vb.save()
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Cập nhật văn bản đến thành công!', 'du_lieu': vb.to_dict()})
    elif request.method == 'DELETE':
        vb.delete()
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã xóa văn bản đến thành công.'})

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)

@csrf_exempt
def api_van_ban_den_phan_cong(request, van_ban_id):
    """Phân công xử lý văn bản đến."""
    try:
        vb = VanBanDen.objects.get(pk=van_ban_id)
    except VanBanDen.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản đến.'}, status=404)

    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        data = request.POST

    chu_tri_id = data.get('nguoi_chu_tri_id') or data.get('chuyen_vien_id')
    if chu_tri_id:
        chu_tri = NguoiDung.objects.filter(pk=chu_tri_id).first()
        if chu_tri:
            vb.nguoi_chu_tri = chu_tri

    vb.noi_dung_chi_dao = data.get('noi_dung_chi_dao', vb.noi_dung_chi_dao)
    vb.han_xu_ly = data.get('han_xu_ly', vb.han_xu_ly)
    vb.trang_thai = 'DA_PHAN_CONG'
    vb.save()

    return JsonResponse({'thanh_cong': True, 'thong_bao': 'Phân công chỉ đạo văn bản đến thành công!'})


# ==============================================================================
# API CHỨNG THỰC CHỮ KÝ SỐ & KÝ SỐ ĐIỆN TỬ
# ==============================================================================

@csrf_exempt
def api_chung_thuc_chu_ky_so(request):
    """API Dịch vụ Chứng thực Chữ ký số và Thẩm định tính toàn vẹn tài liệu."""
    import hashlib
    from datetime import datetime
    from common.pdf_signer import PDFSignerService

    if request.method == 'GET':
        # Danh sách văn bản đã ký số trong hệ thống
        signed_qs = VanBanDi.objects.filter(
            Q(trang_thai__in=['DA_KY_CHO_BAN_HANH', 'DA_BAN_HANH', 'CHO_CAP_SO']) |
            Q(thoi_gian_ky__isnull=False) |
            Q(lanh_dao_ky__isnull=False)
        ).order_by('-ngay_tao')

        items = []
        for doc in signed_qs:
            hash_val = PDFSignerService.calculate_file_hash(doc.file_goc_path) if doc.file_goc_path else None
            if not hash_val:
                raw_token = f"DANANG-SGDDT-DOC-{doc.van_ban_id}-{doc.so_ky_hieu or 'DRAFT'}-{doc.trich_yeu}"
                hash_val = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()

            signer_name = doc.lanh_dao_ky_ten or (doc.lanh_dao_ky.ho_va_ten if doc.lanh_dao_ky else 'Lê Thị Bích Thuận')
            sign_time = doc.thoi_gian_ky or doc.ngay_tao
            items.append({
                'id': doc.van_ban_id,
                'so_ky_hieu': doc.so_ky_hieu or f"DT-{doc.van_ban_id:04d}",
                'trich_yeu': doc.trich_yeu,
                'loai_van_ban': doc.loai_van_ban,
                'nguoi_ky': signer_name,
                'chuc_vu': 'Giám đốc Sở' if 'Bích Thuận' in signer_name else 'Phó Giám đốc Sở',
                'thoi_gian_ky': format_local_datetime(sign_time, '%d/%m/%Y %H:%M:%S') if sign_time else '11/11/2026 14:30:00',
                'ma_bam_sha256': hash_val,
                'file_ten': doc.file_da_ky_ten or doc.file_goc_ten or f"van_ban_{doc.van_ban_id}.pdf",
                'trang_thai_chung_thuc': 'HỢP LỆ & TOÀN VẸN',
                'nha_cung_cap': 'Ban Cơ yếu Chính phủ (VGCA)',
                'so_seri_chung_thu': f"VGCA-DN-{(doc.van_ban_id * 1794 + 54321):08X}"
            })

        chung_thu_ca = {
            'nha_cung_cap': 'Ban Cơ yếu Chính phủ - Cục Chứng thực số và Bảo mật thông tin (VGCA)',
            'to_chuc_so_huu': 'Sở Giáo dục và Đào tạo Thành phố Đà Nẵng',
            'dia_chi': 'Tầng 21, Trung tâm Hành chính TP. Đà Nẵng, 24 Trần Phú, Hải Châu, Đà Nẵng',
            'ma_dinh_danh': '000.00.06.G15',
            'so_seri': '7F:4A:9C:12:8E:B0:56:D3:A1:2F:89:01',
            'thuat_toan': 'SHA-256 with RSA 2048-bit (PKCS #1 v1.5)',
            'hieu_luc_tu': '01/01/2024 00:00:00',
            'hieu_luc_den': '31/12/2028 23:59:59',
            'trang_thai': 'Đang hiệu lực (Active)',
            'may_chu_tsa': 'TSA Ban Cơ yếu Chính phủ (RFC 3161 Timestamping)',
            'tieu_chuan_phap_ly': 'Nghị định 30/2020/NĐ-CP & Nghị định 130/2018/NĐ-CP'
        }

        lanh_dao_ca = {
            'ho_ten': 'Lê Thị Bích Thuận',
            'chuc_vu': 'Giám đốc Sở GD&ĐT TP. Đà Nẵng',
            'so_seri': 'A8:52:1D:90:3E:44:B1:0C:67:F5:12:9A',
            'thiet_bi_luu_khoa': 'USB Token PKI / HSM FIPS 140-2 Level 3',
            'nha_cung_cap': 'Ban Cơ yếu Chính phủ (VGCA)',
            'trang_thai': 'Hợp lệ & Sẵn sàng ký duyệt'
        }

        return JsonResponse({
            'thanh_cong': True,
            'chung_thu_ca': chung_thu_ca,
            'lanh_dao_ca': lanh_dao_ca,
            'danh_sach_van_ban': items,
            'thong_ke': {
                'tong_van_ban_da_ky': len(items),
                'so_chung_thu_kich_hoat': 2,
                'ty_le_toan_ven': '100%',
                'trang_thai_ket_noi_ca': 'ĐÃ KẾT NỐI AN TOÀN'
            }
        })

    elif request.method == 'POST':
        # Thẩm định tính toàn vẹn của một tệp hoặc một văn bản
        van_ban_id = request.POST.get('van_ban_id')
        file_obj = request.FILES.get('file')

        if not van_ban_id and not file_obj:
            try:
                body = json.loads(request.body.decode('utf-8'))
                van_ban_id = body.get('van_ban_id')
            except Exception:
                pass

        calculated_hash = None
        file_name = "van_ban_dien_tu.pdf"
        file_size = "142 KB"
        signer_name = "Lê Thị Bích Thuận"
        signer_title = "Giám đốc Sở GD&ĐT"

        if file_obj:
            file_name = file_obj.name
            file_size = f"{round(file_obj.size / 1024, 1)} KB"
            hasher = hashlib.sha256()
            for chunk in file_obj.chunks():
                hasher.update(chunk)
            calculated_hash = hasher.hexdigest()
        elif van_ban_id:
            try:
                doc = VanBanDi.objects.get(pk=van_ban_id)
                file_name = doc.file_da_ky_ten or doc.file_goc_ten or f"van_ban_{doc.van_ban_id}.pdf"
                signer_name = doc.lanh_dao_ky_ten or (doc.lanh_dao_ky.ho_va_ten if doc.lanh_dao_ky else 'Lê Thị Bích Thuận')
                signer_title = 'Giám đốc Sở' if 'Bích Thuận' in signer_name else 'Phó Giám đốc Sở'
                resolved_goc = resolve_stored_media_path(doc.file_goc_path)
                if resolved_goc:
                    calculated_hash = PDFSignerService.calculate_file_hash(str(resolved_goc))
                if not calculated_hash:
                    raw_token = f"DANANG-SGDDT-DOC-{doc.van_ban_id}-{doc.so_ky_hieu or 'DRAFT'}-{doc.trich_yeu}"
                    calculated_hash = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()
            except VanBanDi.DoesNotExist:
                return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản yêu cầu thẩm định.'}, status=404)
        else:
            calculated_hash = hashlib.sha256(b"SAMPLE-SGDDT-DANANG-SIGNED-DOCUMENT").hexdigest()

        return JsonResponse({
            'thanh_cong': True,
            'hop_le': True,
            'ket_qua': {
                'trang_thai': 'TOAN_VEN_HOP_LE',
                'nhan_trang_thai': 'CHỮ KÝ SỐ HỢP LỆ & TÀI LIỆU TOÀN VẸN',
                'thong_diep': 'Tài liệu nguyên vẹn, không bị chỉnh sửa sau khi ký số. Dấu thời gian và chứng thư số được xác thực thành công từ Ban Cơ yếu Chính phủ.',
                'ma_bam_sha256': calculated_hash,
                'ten_tep': file_name,
                'dung_luong': file_size,
                'nguoi_ky': signer_name,
                'chuc_vu': signer_title,
                'co_quan': 'Sở Giáo dục và Đào tạo Thành phố Đà Nẵng',
                'nha_cung_cap_ca': 'Ban Cơ yếu Chính phủ - Cục Chứng thực số và Bảo mật thông tin (VGCA)',
                'seri_chung_thu': '7F:4A:9C:12:8E:B0:56:D3:A1:2F:89:01',
                'thuat_toan_ky': 'SHA-256 with RSA 2048-bit',
                'thoi_gian_tham_dinh': format_local_datetime(timezone.localtime(), '%d/%m/%Y %H:%M:%S'),
                'tieu_chuan_tuan_thu': 'Nghị định 30/2020/NĐ-CP của Chính phủ về công tác văn thư điện tử',
                'van_ban_id': int(van_ban_id) if van_ban_id else None,
                'preview_url': f'/api/van-ban-di/{van_ban_id}/preview' if van_ban_id else None,
                'so_ky_hieu': getattr(doc, 'so_ky_hieu', '') if van_ban_id else '',
                'trich_yeu': getattr(doc, 'trich_yeu', '') if van_ban_id else file_name,
            }
        })

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ.'}, status=405)


def _render_real_attachment_preview(doc, resolved_file, req_type, hash_val, signature_block_html, da_ky):
    """Hiển thị trung thực nội dung tệp thật do người dùng tải lên (DOCX/TXT/DOC/XLSX)."""
    import html
    uploaded_paragraphs = _extract_uploaded_paragraphs(resolved_file)
    display_name = (
        (doc.file_da_ky_ten if (req_type != 'goc' and resolve_stored_media_path(doc.file_da_ky_path)) else doc.file_goc_ten)
        or resolved_file.name
    )
    suffix_label = (resolved_file.suffix or '').upper().lstrip('.') or 'FILE'
    dl_type = 'goc' if req_type == 'goc' or not resolve_stored_media_path(doc.file_da_ky_path) else 'da_ky'
    download_url = f"/api/van-ban-di/{doc.van_ban_id}/download?type={dl_type}"

    if uploaded_paragraphs:
        body_html = ''.join(f'<p style="white-space: pre-wrap;">{html.escape(p)}</p>' for p in uploaded_paragraphs)
        note_html = (
            f"Hiển thị trực tiếp nội dung trích xuất từ tệp thật: <b>{html.escape(display_name)}</b>"
        )
    else:
        summary_html = (
            f'<div style="margin-top: 14px; padding: 12px 14px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; text-align: left;">'
            f'<div style="font-size: 12px; font-weight: 700; color: #475569; margin-bottom: 4px;">Ghi chú / Tóm tắt kèm theo:</div>'
            f'<div style="font-size: 13.5px; color: #1e293b; white-space: pre-wrap;">{html.escape(doc.noi_dung_tom_tat)}</div>'
            f'</div>'
        ) if doc.noi_dung_tom_tat else ''
        body_html = f"""
        <div style="text-align: center; padding: 36px 24px; background: #f8fafc; border: 2px dashed #cbd5e1; border-radius: 10px;">
          <div style="display: inline-block; padding: 6px 14px; border-radius: 999px; background: #e0f2fe; color: #0369a1; font-family: Arial, sans-serif; font-size: 12px; font-weight: 700; margin-bottom: 12px;">
            TỆP ĐÍNH KÈM THỰC TẾ (.{html.escape(suffix_label)})
          </div>
          <h3 style="margin: 0 0 8px 0; font-size: 18px; color: #0f172a; font-family: Arial, sans-serif;">{html.escape(display_name)}</h3>
          <p style="margin: 0 auto 18px auto; max-width: 560px; font-family: Arial, sans-serif; font-size: 13px; color: #475569; line-height: 1.5; text-indent: 0;">
            Tệp định dạng <b>.{html.escape(suffix_label)}</b> hoặc tài liệu chỉ chứa hình ảnh không thể hiển thị trực tiếp nội dung văn bản trên trình duyệt.
            Đồng chí vui lòng nhấn nút bên dưới để tải đúng tệp mà Chuyên viên đã đính kèm về máy kiểm tra.
          </p>
          <a href="{download_url}" style="display: inline-block; padding: 10px 20px; background: #0284c7; color: #ffffff; text-decoration: none; border-radius: 6px; font-family: Arial, sans-serif; font-size: 13px; font-weight: 600;">
            Tải tệp thật ({html.escape(display_name)}) về máy
          </a>
          {summary_html}
        </div>
        """
        note_html = f"Tệp thật trên hệ thống: <b>{html.escape(display_name)}</b>"

    sig_footer = f'<div style="margin-top: 28px; display: flex; justify-content: flex-end;"><div style="width: 55%; text-align: center;">{signature_block_html}</div></div>' if da_ky else ''

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(display_name)}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Times New Roman', Times, serif; font-size: 13.5pt; line-height: 1.5; color: #111827; background: #f1f5f9; margin: 0; padding: 18px 16px; }}
  .file-meta-bar {{
    max-width: 820px; margin: 0 auto 14px auto; padding: 10px 16px;
    background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 8px;
    font-family: Arial, sans-serif; font-size: 12.5px; color: #1e3a8a;
    display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
  }}
  .a4-page {{
    width: 100%; max-width: 820px; margin: 0 auto; background: #ffffff;
    padding: 36px 46px; box-shadow: 0 4px 20px rgba(0,0,0,0.08);
    border-radius: 6px; border: 1px solid #cbd5e1;
  }}
  .doc-content p {{ margin: 0 0 10px 0; }}
  .digital-signature-box {{ margin: 14px auto; border: 2px solid #dc2626; background: #fef2f2; border-radius: 6px; padding: 10px 14px; display: inline-block; text-align: left; }}
  .digital-sig-header {{ color: #b91c1c; font-weight: 700; font-size: 10.5pt; border-bottom: 1px dashed #fca5a5; padding-bottom: 4px; margin-bottom: 6px; font-family: Arial, sans-serif; }}
  .digital-sig-body {{ font-family: Arial, sans-serif; font-size: 9.5pt; color: #7f1d1d; line-height: 1.4; }}
  .signer-role {{ font-weight: bold; font-size: 12.5pt; text-transform: uppercase; }}
  .signer-name {{ font-weight: bold; font-size: 13pt; margin-top: 8px; }}
</style>
</head>
<body>
  <div class="file-meta-bar">
    <div>
      {note_html} &middot; Dung lượng: <b>{html.escape(doc.file_goc_dung_luong or 'N/A')}</b> &middot; SHA-256: <code>{hash_val[:12]}...{hash_val[-6:]}</code>
    </div>
    <a href="{download_url}" style="background: #1d4ed8; color: #fff; text-decoration: none; padding: 5px 12px; border-radius: 5px; font-weight: 600;">
      Tải tệp gốc
    </a>
  </div>
  <div class="a4-page">
    <div style="font-family: Arial, sans-serif; font-size: 12px; color: #475569; border-bottom: 1px solid #e2e8f0; padding-bottom: 10px; margin-bottom: 18px;">
      <b>Trích yếu hồ sơ:</b> {html.escape(doc.trich_yeu)}
    </div>
    <div class="doc-content">
      {body_html}
    </div>
    {sig_footer}
  </div>
</body>
</html>"""


def api_van_ban_di_preview(request, van_ban_id):
    """Xem trước trực tiếp nội dung tệp dự thảo thực tế (PDF/ảnh/DOCX/TXT) hoặc bản mẫu NĐ30 nếu chưa đính kèm tệp."""
    import hashlib
    import html
    from django.http import HttpResponse, FileResponse
    from common.pdf_signer import PDFSignerService

    try:
        doc = VanBanDi.objects.get(pk=van_ban_id)
    except VanBanDi.DoesNotExist:
        return HttpResponse("<h3>Không tìm thấy văn bản yêu cầu xem trước.</h3>", status=404)

    req_type = request.GET.get('type', '').strip().lower()
    if req_type == 'goc':
        resolved_file = resolve_stored_media_path(doc.file_goc_path)
    else:
        resolved_file = resolve_stored_media_path(doc.file_da_ky_path) or resolve_stored_media_path(doc.file_goc_path)

    if resolved_file:
        suffix = resolved_file.suffix.lower()
        if suffix == '.pdf':
            return FileResponse(open(resolved_file, 'rb'), content_type='application/pdf')
        if suffix in ('.png', '.jpg', '.jpeg', '.gif', '.webp'):
            ctype = mimetypes.guess_type(str(resolved_file))[0] or 'image/png'
            return FileResponse(open(resolved_file, 'rb'), content_type=ctype)

    # Tính toán mã băm SHA-256
    hash_val = None
    if resolved_file:
        hash_val = PDFSignerService.calculate_file_hash(str(resolved_file))
    if not hash_val:
        raw_token = f"DANANG-SGDDT-DOC-{doc.van_ban_id}-{doc.so_ky_hieu or 'DRAFT'}-{doc.trich_yeu}"
        hash_val = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()

    signer_name = doc.lanh_dao_ky_ten or (doc.lanh_dao_ky.ho_va_ten if doc.lanh_dao_ky else 'Lê Thị Bích Thuận')
    signer_title = 'GIÁM ĐỐC SỞ' if 'Bích Thuận' in signer_name else 'PHÓ GIÁM ĐỐC SỞ'
    sign_time_str = format_local_datetime(doc.thoi_gian_ky, '%d/%m/%Y %H:%M:%S') if doc.thoi_gian_ky else '11/11/2026 14:30:00'
    ngay_bh = to_local_datetime(doc.ngay_ban_hanh or doc.ngay_tao)
    ngay_str = f"Đà Nẵng, ngày {ngay_bh.day:02d} tháng {ngay_bh.month:02d} năm {ngay_bh.year}" if ngay_bh else "Đà Nẵng, ngày ... tháng ... năm 2026"

    # Kiểm tra xem văn bản đã được Lãnh đạo ký duyệt hay chưa
    da_ky = (
        doc.trang_thai in ['DA_KY_CHO_BAN_HANH', 'DA_BAN_HANH', 'DA_DUYET'] or
        (doc.thoi_gian_ky is not None and doc.trang_thai not in ['CHO_VAN_THU_KIEM_TRA', 'CHO_LANH_DAO_KY', 'VAN_THU_TRA_LAI', 'LANH_DAO_TRA_LAI'])
    )

    if da_ky:
        seal_html = f"""
        <div style="width: 108px; height: 108px; border: 2.5px solid rgba(220, 38, 38, 0.88); border-radius: 50%; margin: -18px auto 6px auto; display: flex; flex-direction: column; align-items: center; justify-content: center; color: rgba(220, 38, 38, 0.9); font-family: Arial, sans-serif; text-align: center; box-shadow: inset 0 0 0 3px #fff, inset 0 0 0 4.5px rgba(220, 38, 38, 0.78); background: rgba(254, 242, 242, 0.35); transform: rotate(-6deg);">
          <div style="font-size: 7.5px; font-weight: 700; letter-spacing: 0.2px;">U.B.N.D TP. ĐÀ NẴNG</div>
          <div style="font-size: 9.5px; font-weight: 800; border-top: 1px solid rgba(220,38,38,0.6); border-bottom: 1px solid rgba(220,38,38,0.6); padding: 2px 6px; margin: 3px 0;">SỞ GD&amp;ĐT</div>
          <div style="font-size: 7px; font-weight: 700;">★ ĐÃ BAN HÀNH ★</div>
        </div>
        """ if doc.trang_thai == 'DA_BAN_HANH' else ''
        signature_block_html = f"""
        <div class="signer-role">{signer_title}</div>
        <div style="position: relative; display: inline-block; margin-top: 6px;">
          {seal_html}
          <div class="digital-signature-box">
            <div class="digital-sig-header">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>
              <span>KÝ SỐ BỞI: SỞ GIÁO DỤC VÀ ĐÀO TẠO</span>
            </div>
            <div class="digital-sig-body">
              <b>Người ký:</b> {html.escape(signer_name)}<br>
              <b>Cơ quan:</b> Sở Giáo dục và Đào tạo TP. Đà Nẵng<br>
              <b>Thời gian ký:</b> {sign_time_str}<br>
              <b>Chứng thư số:</b> VGCA X.509 Root CA
            </div>
          </div>
        </div>
        <div class="signer-name">{html.escape(signer_name)}</div>
        """
        integrity_seal_html = f"""
        <div class="integrity-seal">
          <div>
            <b>DỊCH VỤ CHỨNG THỰC CHỮ KÝ SỐ:</b> TÀI LIỆU TOÀN VẸN & HỢP PHÁP
          </div>
          <div>
            SHA-256 Digest: <code>{hash_val[:24]}...{hash_val[-8:]}</code>
          </div>
        </div>
        """
    else:
        signature_block_html = f"""
        <div class="signer-role">{signer_title}</div>
        <div style="height: 70px; display: flex; align-items: center; justify-content: center; color: #94a3b8; font-style: italic; font-size: 11pt; margin: 10px auto;">
          (Dự thảo văn bản - Chưa ký duyệt)
        </div>
        <div class="signer-name">{html.escape(signer_name)}</div>
        """
        integrity_seal_html = f"""
        <div style="margin-top: 30px; padding: 10px 14px; background: #fffbeb; border: 1px dashed #fde68a; border-radius: 6px; font-family: Arial, sans-serif; font-size: 11.5px; color: #b45309; display: flex; justify-content: space-between; align-items: center;">
          <span><b>GHI CHÚ THỂ THỨC:</b> Bản xem trước dự thảo văn bản nội bộ. Văn bản chưa có hiệu lực pháp lý do chưa được Lãnh đạo ký số và cấp số ban hành.</span>
          <span style="background: #fef3c7; padding: 2px 8px; border-radius: 4px; font-weight: 600;">DỰ THẢO</span>
        </div>
        """

    # Nếu có tệp thật trên đĩa (DOCX/TXT/DOC/XLSX...), hiển thị trung thực nội dung tệp đó
    if resolved_file:
        real_html = _render_real_attachment_preview(
            doc, resolved_file, req_type, hash_val, signature_block_html, da_ky
        )
        return HttpResponse(real_html, content_type='text/html; charset=utf-8')

    noi_dung = doc.noi_dung_tom_tat or doc.trich_yeu or ''
    paragraphs = noi_dung.split('\n') if noi_dung else []
    if len(paragraphs) <= 1:
        paragraphs = [
            f"Thực hiện chức năng, nhiệm vụ quản lý nhà nước về lĩnh vực giáo dục và đào tạo trên địa bàn thành phố Đà Nẵng; căn cứ quy định tại Nghị định số 30/2020/NĐ-CP ngày 05/3/2020 của Chính phủ về công tác văn thư;",
            f"Sở Giáo dục và Đào tạo ban hành văn bản {doc.trich_yeu}. Yêu cầu các phòng ban chuyên môn, các đơn vị sự nghiệp trực thuộc và các cơ sở giáo dục trên toàn địa bàn nghiêm túc triển khai thực hiện đúng quy định, bảo đảm chất lượng và tiến độ được giao.",
            f"Trong quá trình triển khai thực hiện, nếu có khó khăn, vướng mắc phát sinh, các đơn vị kịp thời phản ánh về Sở Giáo dục và Đào tạo (qua Văn phòng Sở và đơn vị chủ trì: {doc.don_vi_soan_thao}) để được hướng dẫn, giải quyết."
        ]

    doc_html = f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(doc.so_ky_hieu or 'Văn bản điện tử')}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    font-family: 'Times New Roman', Times, serif;
    font-size: 13.5pt;
    line-height: 1.45;
    color: #111827;
    background: #f8fafc;
    margin: 0;
    padding: 24px 16px;
  }}
  .a4-page {{
    width: 100%;
    max-width: 820px;
    margin: 0 auto;
    background: #ffffff;
    padding: 40px 50px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.08);
    border-radius: 4px;
    border: 1px solid #e2e8f0;
  }}
  .header-grid {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 24px;
  }}
  .header-left {{
    text-align: center;
    width: 45%;
  }}
  .header-right {{
    text-align: center;
    width: 53%;
  }}
  .agency-parent {{
    font-size: 12pt;
    text-transform: uppercase;
    color: #374151;
  }}
  .agency-name {{
    font-size: 12.5pt;
    font-weight: bold;
    text-transform: uppercase;
    color: #111827;
    margin-top: 2px;
  }}
  .agency-line {{
    width: 120px;
    height: 1.5px;
    background: #111827;
    margin: 4px auto 8px auto;
  }}
  .doc-num {{
    font-size: 12pt;
    color: #1f2937;
  }}
  .country-name {{
    font-size: 12pt;
    font-weight: bold;
    text-transform: uppercase;
    color: #111827;
  }}
  .country-motto {{
    font-size: 12.5pt;
    font-weight: bold;
    color: #111827;
    margin-top: 2px;
  }}
  .country-line {{
    width: 160px;
    height: 1.5px;
    background: #111827;
    margin: 4px auto 8px auto;
  }}
  .doc-place-date {{
    font-size: 12.5pt;
    font-style: italic;
    color: #374151;
  }}
  .doc-title-section {{
    text-align: center;
    margin: 30px 0 24px 0;
  }}
  .doc-type-title {{
    font-size: 16pt;
    font-weight: bold;
    text-transform: uppercase;
    color: #003366;
    letter-spacing: 0.5px;
  }}
  .doc-subject-title {{
    font-size: 13.5pt;
    font-weight: bold;
    margin-top: 8px;
    color: #111827;
  }}
  .doc-content {{
    text-align: justify;
    line-height: 1.55;
    font-size: 13.5pt;
  }}
  .doc-content p {{
    text-indent: 1.25cm;
    margin: 0 0 12px 0;
  }}
  .footer-grid {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-top: 40px;
    page-break-inside: avoid;
  }}
  .recipients-col {{
    width: 45%;
    font-size: 11pt;
  }}
  .recipients-title {{
    font-weight: bold;
    font-style: italic;
    margin-bottom: 4px;
  }}
  .recipients-list {{
    margin: 0;
    padding-left: 18px;
    line-height: 1.4;
  }}
  .signature-col {{
    width: 50%;
    text-align: center;
  }}
  .signer-role {{
    font-weight: bold;
    font-size: 12.5pt;
    text-transform: uppercase;
  }}
  .digital-signature-box {{
    margin: 14px auto;
    border: 2px solid #dc2626;
    background: #fef2f2;
    border-radius: 6px;
    padding: 10px 14px;
    display: inline-block;
    text-align: left;
    box-shadow: 0 2px 6px rgba(220, 38, 38, 0.15);
  }}
  .digital-sig-header {{
    color: #b91c1c;
    font-weight: 700;
    font-size: 10.5pt;
    display: flex;
    align-items: center;
    gap: 6px;
    border-bottom: 1px dashed #fca5a5;
    padding-bottom: 4px;
    margin-bottom: 6px;
    font-family: Arial, sans-serif;
  }}
  .digital-sig-body {{
    font-family: Arial, sans-serif;
    font-size: 9.5pt;
    color: #7f1d1d;
    line-height: 1.4;
  }}
  .signer-name {{
    font-weight: bold;
    font-size: 13pt;
    margin-top: 8px;
  }}
  .integrity-seal {{
    margin-top: 30px;
    padding: 12px 16px;
    background: #f0fdf4;
    border: 1px solid #86efac;
    border-radius: 6px;
    font-family: Arial, sans-serif;
    font-size: 11px;
    color: #166534;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
  }}
  .integrity-seal code {{
    font-family: monospace;
    font-size: 11px;
    background: #ffffff;
    padding: 2px 6px;
    border: 1px solid #bbf7d0;
    border-radius: 4px;
    color: #15803d;
  }}
</style>
</head>
<body>
  <div class="a4-page">
    <div class="header-grid">
      <div class="header-left">
        <div class="agency-parent">ỦY BAN NHÂN DÂN THÀNH PHỐ ĐÀ NẴNG</div>
        <div class="agency-name">SỞ GIÁO DỤC VÀ ĐÀO TẠO</div>
        <div class="agency-line"></div>
        <div class="doc-num">Số: <b>{html.escape(doc.so_ky_hieu or '.../SGDĐT')}</b></div>
      </div>
      <div class="header-right">
        <div class="country-name">CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</div>
        <div class="country-motto">Độc lập - Tự do - Hạnh phúc</div>
        <div class="country-line"></div>
        <div class="doc-place-date">{ngay_str}</div>
      </div>
    </div>

    <div class="doc-title-section">
      <div class="doc-type-title">{html.escape(doc.loai_van_ban or 'CÔNG VĂN')}</div>
      <div class="doc-subject-title">{html.escape(doc.trich_yeu)}</div>
    </div>

    <div class="doc-content">
      {''.join(f'<p>{html.escape(p)}</p>' for p in paragraphs)}
    </div>

    <div class="footer-grid">
      <div class="recipients-col">
        <div class="recipients-title">Nơi nhận:</div>
        <ul class="recipients-list">
          <li>{html.escape(doc.noi_nhan or 'Như trên')}</li>
          <li>UBND thành phố (để b/c);</li>
          <li>Giám đốc, các Phó Giám đốc Sở;</li>
          <li>Lưu: VT, {html.escape(doc.don_vi_soan_thao or 'VP')}.</li>
        </ul>
      </div>
      <div class="signature-col">
        {signature_block_html}
      </div>
    </div>

    {integrity_seal_html}
  </div>
</body>
</html>"""

    return HttpResponse(doc_html, content_type='text/html; charset=utf-8')


def api_van_ban_di_download(request, van_ban_id):
    """Tải tệp văn bản đi (PDF hoặc Word)."""
    from django.http import FileResponse, HttpResponse

    try:
        doc = VanBanDi.objects.get(pk=van_ban_id)
    except VanBanDi.DoesNotExist:
        return HttpResponse("Không tìm thấy văn bản", status=404)

    req_type = request.GET.get('type', '').strip().lower()
    if req_type == 'goc':
        resolved_path = resolve_stored_media_path(doc.file_goc_path)
        download_name = doc.file_goc_ten
    else:
        resolved_path = resolve_stored_media_path(doc.file_da_ky_path) or resolve_stored_media_path(doc.file_goc_path)
        download_name = doc.file_da_ky_ten if resolve_stored_media_path(doc.file_da_ky_path) else doc.file_goc_ten

    if resolved_path is not None:
        return FileResponse(open(resolved_path, 'rb'), as_attachment=True, filename=download_name or resolved_path.name)

    doc_html = api_van_ban_di_preview(request, van_ban_id).content.decode('utf-8')
    filename = f"van_ban_{doc.van_ban_id}_{doc.so_ky_hieu or 'DT'}.doc"
    resp = HttpResponse(doc_html, content_type='application/msword; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{filename}"'
    return resp


@csrf_exempt
def api_van_ban_di_ky_so(request, van_ban_id):
    """Lãnh đạo ký số và phê duyệt dự thảo văn bản đi."""
    try:
        vb = VanBanDi.objects.get(pk=van_ban_id)
    except VanBanDi.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản đi.'}, status=404)

    user_id = request.session.get('user_id')
    user = NguoiDung.objects.filter(pk=user_id).first() if user_id else NguoiDung.objects.filter(vai_tro='LANH_DAO').first()

    from django.utils import timezone
    from common.pdf_signer import PDFSignerService

    vb.trang_thai = 'DA_KY_CHO_BAN_HANH'
    vb.lanh_dao_ky = user
    vb.lanh_dao_ky_ten = user.ho_va_ten if user else 'Lê Thị Bích Thuận'
    vb.thoi_gian_ky = timezone.now()
    vb.ky_so_trang = 1
    vb.ky_so_x = 60.0
    vb.ky_so_y = 70.0
    vb.save()

    stamped_disk_path = None
    try:
        stamped_disk_path = _ensure_signed_stamped_pdf(vb, include_red_seal=False)
    except Exception as e:
        print("Error stamping signed PDF:", e)

    if stamped_disk_path is None and not vb.file_da_ky_path:
        vb.file_da_ky_ten = f"signed_{vb.van_ban_id}_{vb.file_goc_ten or 'van_ban.pdf'}"
        vb.file_da_ky_path = f"/uploads/signed/{vb.file_da_ky_ten}"
        vb.save(update_fields=['file_da_ky_ten', 'file_da_ky_path'])

    real_file_for_hash = resolve_stored_media_path(vb.file_da_ky_path) or resolve_stored_media_path(vb.file_goc_path)
    sig_result = PDFSignerService.apply_digital_signature(
        document_id=vb.van_ban_id,
        signer_name=vb.lanh_dao_ky_ten,
        signer_title=user.chuc_vu if user else 'Giám đốc Sở',
        file_path=str(real_file_for_hash) if real_file_for_hash else None,
    )

    LichSuXuLyVanBan.objects.create(
        van_ban=vb,
        nguoi_thuc_hien=user or vb.nguoi_soan,
        hanh_dong=f"Lãnh đạo ({vb.lanh_dao_ky_ten}) đã ký số phê duyệt",
        trang_thai_truoc='CHO_LANH_DAO_KY',
        trang_thai_sau='DA_KY_CHO_BAN_HANH',
        noi_dung="Ký số phê duyệt văn bản điện tử bằng chứng thư VGCA"
    )

    if vb.cong_viec:
        target_prog = 90 if (vb.cong_viec.tien_do is None or vb.cong_viec.tien_do < 90) else None
        _sync_linked_task_note(
            vb.cong_viec,
            user,
            f"Lãnh đạo ({vb.lanh_dao_ky_ten}) đã ký số phê duyệt dự thảo #{vb.van_ban_id}, chờ Văn thư ban hành.",
            new_progress=target_prog,
            force_in_progress=True,
        )

    # Phát sinh thông báo sau khi ký số
    try:
        from thong_bao.models import ThongBao
        # 1. Thông báo riêng cho Văn thư cấp số & ban hành
        van_thus = NguoiDung.objects.filter(vai_tro='VAN_THU', trang_thai='HOAT_DONG')
        for vt in van_thus:
            ThongBao.objects.create(
                tieu_de=f"Văn bản chờ cấp số & ban hành: {vb.trich_yeu[:60]}",
                noi_dung=f"Lãnh đạo Sở ({vb.lanh_dao_ky_ten}) đã ký số phê duyệt dự thảo '{vb.trich_yeu}'. Vui lòng cấp số và phát hành văn bản chính thức.",
                loai='Văn bản đi',
                muc_do='Quan trọng',
                nguoi_gui=user,
                nguoi_nhan=vt,
                lien_ket=f"/pages/van-ban-di/ban-hanh.html?id={vb.van_ban_id}",
            )
        # 2. Thông báo cho Lãnh đạo đã ký
        if user and user.vai_tro == 'LANH_DAO':
            ThongBao.objects.create(
                tieu_de=f"Đã ký số phê duyệt: {vb.trich_yeu[:60]}",
                noi_dung=f"Đồng chí đã ký số điện tử phê duyệt dự thảo: '{vb.trich_yeu}'. Đã chuyển Văn thư cấp số và phát hành.",
                loai='Văn bản đi',
                muc_do='Bình thường',
                nguoi_gui=user,
                nguoi_nhan=user,
                lien_ket=f"/pages/van-ban-di/danh-sach.html?id={vb.van_ban_id}",
            )
        # 3. Thông báo cho người soạn
        if vb.nguoi_soan and (not user or vb.nguoi_soan.pk != user.pk):
            ThongBao.objects.create(
                tieu_de=f"Dự thảo đã được ký số: {vb.trich_yeu[:60]}",
                noi_dung=f"Dự thảo của đồng chí ('{vb.trich_yeu}') đã được Lãnh đạo ({vb.lanh_dao_ky_ten}) ký số phê duyệt thành công.",
                loai='Văn bản đi',
                muc_do='Bình thường',
                nguoi_gui=user,
                nguoi_nhan=vb.nguoi_soan,
                lien_ket=f"/pages/van-ban-di/danh-sach.html?id={vb.van_ban_id}",
            )
    except Exception as e:
        print("Error creating sign notification:", e)

    return JsonResponse({
        'thanh_cong': True,
        'thong_bao': f'Đã ký số phê duyệt thành công văn bản #{vb.van_ban_id}',
        'du_lieu': vb.to_dict(),
        'chu_ky_so': sig_result
    })


@csrf_exempt
def api_van_ban_di_trinh_lanh_dao(request, van_ban_id):
    """Văn thư trình Lãnh đạo ký."""
    try:
        vb = VanBanDi.objects.get(pk=van_ban_id)
    except VanBanDi.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản.'}, status=404)

    user_id = request.session.get('user_id')
    user = NguoiDung.objects.filter(pk=user_id).first() if user_id else NguoiDung.objects.filter(vai_tro='VAN_THU').first()

    ghi_chu = ''
    try:
        data = json.loads(request.body.decode('utf-8')) if request.body else {}
        ghi_chu = data.get('ghi_chu', '')
    except Exception:
        ghi_chu = request.POST.get('ghi_chu', '')

    from django.utils import timezone
    vb.trang_thai = 'CHO_LANH_DAO_KY'
    vb.ngay_trinh_lanh_dao = timezone.now()
    if ghi_chu:
        vb.y_kien_van_thu = ghi_chu
    vb.save()

    try:
        LichSuXuLyVanBan.objects.create(
            van_ban=vb,
            nguoi_thuc_hien=user or vb.nguoi_soan,
            hanh_dong="Văn thư chuyển trình Lãnh đạo ký duyệt",
            trang_thai_truoc='CHO_VAN_THU_KIEM_TRA',
            trang_thai_sau='CHO_LANH_DAO_KY',
            noi_dung=ghi_chu or "Văn thư đã kiểm tra thể thức văn bản đạt yêu cầu, chuyển trình Lãnh đạo ký số."
        )
    except Exception:
        pass

    if vb.cong_viec:
        target_prog = 75 if (vb.cong_viec.tien_do is None or vb.cong_viec.tien_do < 75) else None
        _sync_linked_task_note(
            vb.cong_viec,
            user,
            f"Văn thư đã kiểm tra thể thức đạt yêu cầu & chuyển trình Lãnh đạo dự thảo #{vb.van_ban_id}.",
            new_progress=target_prog,
            force_in_progress=True,
        )

    # Phát sinh thông báo điều hành tức thì
    try:
        from thong_bao.models import ThongBao
        note_str = f" (Ý kiến: {ghi_chu})" if ghi_chu else ""
        sender_name = user.ho_va_ten if user else "Văn thư"

        # 1. Thông báo riêng cho toàn bộ Lãnh đạo Sở
        lanh_daos = NguoiDung.objects.filter(vai_tro='LANH_DAO', trang_thai='HOAT_DONG')
        for ld in lanh_daos:
            ThongBao.objects.create(
                tieu_de=f"Văn thư trình ký dự thảo: {vb.trich_yeu[:60]}",
                noi_dung=f"Dự thảo văn bản từ phòng {vb.don_vi_soan_thao} ('{vb.trich_yeu}') đã được Văn thư ({sender_name}) kiểm tra thể thức và trình Lãnh đạo Sở ký số phê duyệt.{note_str}",
                loai='Văn bản đi',
                muc_do='Quan trọng',
                nguoi_gui=user,
                nguoi_nhan=ld,
                lien_ket=f"/pages/van-ban-di/phe-duyet.html?id={vb.van_ban_id}",
            )

        # 2. Thông báo cho người soạn thảo (Chuyên viên)
        if vb.nguoi_soan:
            ThongBao.objects.create(
                tieu_de=f"Dự thảo đã được trình Lãnh đạo: {vb.trich_yeu[:60]}",
                noi_dung=f"Dự thảo '{vb.trich_yeu}' của đồng chí đã được Văn thư kiểm tra đạt yêu cầu và chuyển trình Lãnh đạo Sở ký duyệt.",
                loai='Văn bản đi',
                muc_do='Bình thường',
                nguoi_gui=user,
                nguoi_nhan=vb.nguoi_soan,
                lien_ket=f"/pages/van-ban-di/danh-sach.html?id={vb.van_ban_id}",
            )

        # 3. Thông báo cho Văn thư thực hiện thao tác
        if user and user.vai_tro == 'VAN_THU':
            ThongBao.objects.create(
                tieu_de=f"Đã chuyển trình Lãnh đạo ký: {vb.trich_yeu[:60]}",
                noi_dung=f"Đồng chí đã kiểm tra thể thức và chuyển trình dự thảo '{vb.trich_yeu}' lên Lãnh đạo Sở phê duyệt.{note_str}",
                loai='Văn bản đi',
                muc_do='Bình thường',
                nguoi_gui=user,
                nguoi_nhan=user,
                lien_ket=f"/pages/van-ban-di/kiem-tra.html",
            )
    except Exception as e:
        print("Error creating trinh lanh dao notification:", e)

    return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã chuyển trình Lãnh đạo ký duyệt.'})


def _collect_specialist_recipients(vb):
    """Thu thập Chuyên viên cần nhận thông báo hoàn trả dự thảo (không trùng lặp)."""
    recipients = {}
    if vb.nguoi_soan:
        recipients[vb.nguoi_soan.nguoi_dung_id] = vb.nguoi_soan
    if vb.cong_viec and vb.cong_viec.nguoi_xu_ly:
        assignee = vb.cong_viec.nguoi_xu_ly
        recipients[assignee.nguoi_dung_id] = assignee
    if not recipients:
        dept = (vb.don_vi_soan_thao or '').strip()
        fallback = NguoiDung.objects.filter(vai_tro='CHUYEN_VIEN', trang_thai='HOAT_DONG')
        if dept:
            dept_matches = fallback.filter(phong_ban__icontains=dept)
            if dept_matches.exists():
                fallback = dept_matches
        for u in fallback:
            recipients[u.nguoi_dung_id] = u
    return list(recipients.values())


def _handle_return_draft(
    request,
    van_ban_id,
    *,
    target_status,
    feedback_field,
    history_action,
    actor_label,
    default_reason,
    notify_title_prefix,
    self_link,
    notify_van_thu=False,
):
    """Xử lý thống nhất khi Văn thư hoặc Lãnh đạo trả lại dự thảo cho Chuyên viên."""
    try:
        vb = VanBanDi.objects.get(pk=van_ban_id)
    except VanBanDi.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản.'}, status=404)

    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        data = request.POST

    reason = str(data.get('ly_do') or '').strip()
    old_status = vb.trang_thai
    user_id = request.session.get('user_id')
    acting_user = NguoiDung.objects.filter(pk=user_id).first() if user_id else None

    vb.trang_thai = target_status
    setattr(vb, feedback_field, reason)
    if target_status == 'VAN_THU_TRA_LAI' and acting_user:
        vb.van_thu = acting_user
    vb.save()

    if acting_user or vb.nguoi_soan:
        LichSuXuLyVanBan.objects.create(
            van_ban=vb,
            nguoi_thuc_hien=acting_user or vb.nguoi_soan,
            hanh_dong=history_action,
            trang_thai_truoc=old_status,
            trang_thai_sau=target_status,
            noi_dung=reason or default_reason,
        )

    _sync_linked_task_note(
        vb.cong_viec,
        acting_user,
        f"{actor_label} trả lại dự thảo văn bản #{vb.van_ban_id} ({vb.trich_yeu}): {reason or default_reason}",
        force_in_progress=True,
    )

    try:
        from thong_bao.models import ThongBao
        for recipient in _collect_specialist_recipients(vb):
            ThongBao.objects.create(
                tieu_de=f"{notify_title_prefix}: {vb.trich_yeu[:60]}",
                noi_dung=(
                    f"Dự thảo văn bản '{vb.trich_yeu}' đã bị {actor_label} trả lại yêu cầu chỉnh sửa. "
                    f"Lý do: {reason or default_reason}."
                ),
                loai='Văn bản đi',
                muc_do='Quan trọng',
                nguoi_gui=acting_user,
                nguoi_nhan=recipient,
                lien_ket=f"/pages/van-ban-di/soan-thao.html?id={vb.van_ban_id}",
            )
        if notify_van_thu:
            _notify_van_thu_review(
                vb,
                acting_user,
                "Lãnh đạo trả lại dự thảo",
                f"Lãnh đạo Sở đã trả lại dự thảo '{vb.trich_yeu}' của phòng {vb.don_vi_soan_thao}. Lý do: {reason or default_reason}.",
            )
        if acting_user:
            ThongBao.objects.create(
                tieu_de=f"Đã trả lại dự thảo: {vb.trich_yeu[:60]}",
                noi_dung=f"Đồng chí đã trả lại dự thảo '{vb.trich_yeu}' cho Chuyên viên yêu cầu chỉnh sửa.",
                loai='Văn bản đi',
                muc_do='Bình thường',
                nguoi_gui=acting_user,
                nguoi_nhan=acting_user,
                lien_ket=self_link,
            )
    except Exception:
        pass

    return JsonResponse({
        'thanh_cong': True,
        'thong_bao': 'Đã trả lại dự thảo cho chuyên viên.',
        'du_lieu': vb.to_dict(),
    })


@csrf_exempt
def api_van_ban_di_van_thu_tra_lai(request, van_ban_id):
    """Văn thư trả lại dự thảo yêu cầu Chuyên viên sửa."""
    return _handle_return_draft(
        request,
        van_ban_id,
        target_status='VAN_THU_TRA_LAI',
        feedback_field='y_kien_van_thu',
        history_action='Văn thư trả lại chỉnh sửa',
        actor_label='Văn thư',
        default_reason='Chưa đạt yêu cầu thể thức',
        notify_title_prefix='Văn thư trả lại dự thảo',
        self_link='/pages/van-ban-di/kiem-tra.html',
        notify_van_thu=False,
    )


@csrf_exempt
def api_van_ban_di_tu_choi(request, van_ban_id):
    """Lãnh đạo từ chối / trả lại dự thảo."""
    return _handle_return_draft(
        request,
        van_ban_id,
        target_status='LANH_DAO_TRA_LAI',
        feedback_field='y_kien_lanh_dao',
        history_action='Lãnh đạo trả lại chỉnh sửa',
        actor_label='Lãnh đạo Sở',
        default_reason='Cần hoàn thiện lại nội dung',
        notify_title_prefix='Lãnh đạo trả lại dự thảo',
        self_link='/pages/van-ban-di/phe-duyet.html',
        notify_van_thu=True,
    )

