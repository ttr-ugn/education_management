import json
import time
from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.db import IntegrityError
from django.db.models import Q
from .models import HoSoLuuTru, VanBanBanHanh
from authentication.models import NguoiDung

def danh_sach_ho_so(request):
    return render(request, 'ho_so/danh-sach.html')

def chi_tiet_ho_so(request):
    return render(request, 'ho_so/chi-tiet.html')

def them_sua_ho_so(request):
    return render(request, 'ho_so/them-sua.html')

# ==============================================================================
# API HỒ SƠ LƯU TRỮ
# ==============================================================================

@csrf_exempt
def api_ho_so_list(request):
    """Danh sách hồ sơ lưu trữ hoặc lập mới hồ sơ."""
    if request.method == 'GET':
        q = request.GET.get('q')
        tinh_trang = request.GET.get('tinh_trang')
        nam_tai_lieu = request.GET.get('nam_tai_lieu')
        don_vi = request.GET.get('don_vi')

        qs = HoSoLuuTru.objects.all().order_by('-ngay_tao')
        if q:
            qs = qs.filter(Q(tieu_de__icontains=q) | Q(ma_ho_so__icontains=q))
        if tinh_trang:
            if tinh_trang in ['DA_LUU_TRU', 'DA_NOP_LUU_TRU']:
                qs = qs.filter(Q(tinh_trang='DA_LUU_TRU') | Q(tinh_trang='DA_NOP_LUU_TRU'))
            else:
                qs = qs.filter(tinh_trang=tinh_trang)
        if nam_tai_lieu:
            try:
                qs = qs.filter(nam_tai_lieu=int(nam_tai_lieu))
            except (ValueError, TypeError):
                pass
        if don_vi:
            qs = qs.filter(don_vi__icontains=don_vi)

        return JsonResponse({'thanh_cong': True, 'du_lieu': [hs.to_dict() for hs in qs], 'tong_so': qs.count()})

    elif request.method == 'POST':
        try:
            data = json.loads(request.body.decode('utf-8')) if request.body else {}
        except Exception:
            data = request.POST

        tieu_de = (data.get('tieu_de') or '').strip()
        if not tieu_de:
            return JsonResponse(
                {'thanh_cong': False, 'thong_bao': 'Vui lòng nhập tiêu đề hồ sơ.'},
                status=400,
            )

        ma_hs = (data.get('ma_ho_so') or '').strip() or f"HS-{int(time.time())}"
        if HoSoLuuTru.objects.filter(ma_ho_so__iexact=ma_hs).exists():
            return JsonResponse(
                {
                    'thanh_cong': False,
                    'thong_bao': f"Mã số hồ sơ '{ma_hs}' đã tồn tại trên hệ thống. Vui lòng chọn mã số hồ sơ khác.",
                },
                status=400,
            )

        raw_year = data.get('nam_tai_lieu', 2026)
        try:
            nam_tai_lieu = int(raw_year) if str(raw_year).strip() else 2026
        except (ValueError, TypeError):
            return JsonResponse(
                {'thanh_cong': False, 'thong_bao': 'Năm tài liệu không hợp lệ.'},
                status=400,
            )

        user_id = request.session.get('user_id')
        user = NguoiDung.objects.filter(pk=user_id).first() if user_id else NguoiDung.objects.first()

        try:
            hs = HoSoLuuTru.objects.create(
                ma_ho_so=ma_hs,
                tieu_de=tieu_de,
                don_vi=(data.get('don_vi') or '').strip() or 'Văn phòng Sở GD&ĐT',
                nam_tai_lieu=nam_tai_lieu,
                thoi_han_bao_quan=(data.get('thoi_han_bao_quan') or '').strip() or '10 năm',
                mo_ta=(data.get('mo_ta') or '').strip(),
                nguoi_lap=user,
                tinh_trang='DANG_THU_THAP'
            )
        except IntegrityError:
            return JsonResponse(
                {
                    'thanh_cong': False,
                    'thong_bao': f"Mã số hồ sơ '{ma_hs}' đã tồn tại trên hệ thống. Vui lòng chọn mã số hồ sơ khác.",
                },
                status=400,
            )
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Lập hồ sơ lưu trữ mới thành công!', 'du_lieu': hs.to_dict()})

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)

@csrf_exempt
def api_ho_so_detail(request, ho_so_id):
    """Chi tiết, cập nhật hoặc xóa hồ sơ."""
    try:
        hs = HoSoLuuTru.objects.get(pk=ho_so_id)
    except HoSoLuuTru.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy hồ sơ lưu trữ.'}, status=404)

    if request.method == 'GET':
        return JsonResponse({'thanh_cong': True, 'du_lieu': hs.to_dict()})
    elif request.method in ('PUT', 'POST'):
        try:
            data = json.loads(request.body.decode('utf-8')) if request.body else {}
        except Exception:
            data = request.POST
        for f in ['tieu_de', 'don_vi', 'thoi_han_bao_quan', 'mo_ta', 'tinh_trang']:
            if f in data and data[f] is not None:
                setattr(hs, f, data[f])
        if 'nam_tai_lieu' in data and str(data['nam_tai_lieu']).strip():
            try:
                hs.nam_tai_lieu = int(data['nam_tai_lieu'])
            except (ValueError, TypeError):
                return JsonResponse({'thanh_cong': False, 'thong_bao': 'Năm tài liệu không hợp lệ.'}, status=400)
        try:
            hs.save()
        except IntegrityError:
            return JsonResponse({'thanh_cong': False, 'thong_bao': 'Mã số hồ sơ bị trùng lặp.'}, status=400)
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Cập nhật hồ sơ thành công!', 'du_lieu': hs.to_dict()})
    elif request.method == 'DELETE':
        hs.delete()
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã xóa hồ sơ thành công.'})

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Phương thức không hỗ trợ'}, status=405)

@csrf_exempt
def api_ho_so_van_ban(request, ho_so_id):
    """Danh sách văn bản trong hồ sơ."""
    from ho_so.services import ArchivalDocumentService

    try:
        hs = HoSoLuuTru.objects.get(pk=ho_so_id)
    except HoSoLuuTru.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy hồ sơ.'}, status=404)

    docs = VanBanBanHanh.objects.filter(ho_so=hs).select_related('ho_so').order_by('-ngay_ban_hanh', 'van_ban_id')
    du_lieu = [ArchivalDocumentService.serialize_document(d) for d in docs]
    return JsonResponse({'thanh_cong': True, 'du_lieu': du_lieu, 'tong_so': len(du_lieu)})

@csrf_exempt
def api_ho_so_van_ban_kha_dung(request, ho_so_id):
    """Danh sách văn bản đã ban hành có thể bổ sung (hoặc chuyển) vào hồ sơ này."""
    from ho_so.services import ArchivalDocumentService
    from van_ban.models import VanBanDi
    from van_ban.views import _sync_published_doc_to_archive

    try:
        hs = HoSoLuuTru.objects.get(pk=ho_so_id)
    except HoSoLuuTru.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy hồ sơ.'}, status=404)

    # Bảo đảm mọi VanBanDi đã ban hành đều có bản ghi trong VanBanBanHanh để có thể thêm vào hồ sơ
    for vb in VanBanDi.objects.filter(trang_thai='DA_BAN_HANH').order_by('-van_ban_id'):
        if VanBanBanHanh.objects.filter(van_ban_di=vb).exists():
            continue
        matched = (
            VanBanBanHanh.objects.filter(trich_yeu=vb.trich_yeu, van_ban_di__isnull=True).first()
            if vb.trich_yeu else None
        )
        if matched:
            matched.van_ban_di = vb
            matched.save(update_fields=['van_ban_di'])
            continue
        _sync_published_doc_to_archive(vb, None)

    docs = (
        VanBanBanHanh.objects.exclude(ho_so=hs)
        .select_related('ho_so')
        .order_by('-ngay_ban_hanh', '-van_ban_id')[:100]
    )
    du_lieu = [ArchivalDocumentService.serialize_document(d) for d in docs]
    return JsonResponse({'thanh_cong': True, 'du_lieu': du_lieu, 'tong_so': len(du_lieu)})


def _render_van_ban_ban_hanh_response(van_ban_id: int, as_download: bool):
    """Trả về response xem trước (PDF inline hoặc HTML A4) hay tải về (PDF/.doc) cho văn bản lưu trữ."""
    from django.http import FileResponse, HttpResponse
    from ho_so.services import ArchivalDocumentService

    try:
        doc = VanBanBanHanh.objects.select_related('ho_so').get(pk=van_ban_id)
    except VanBanBanHanh.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản lưu trữ.'}, status=404)

    _, disk_path, is_pdf = ArchivalDocumentService.resolve_attachment(doc.tep_dinh_kem)
    if is_pdf and disk_path is not None:
        return FileResponse(
            open(disk_path, 'rb'),
            as_attachment=as_download,
            filename=disk_path.name if as_download else None,
            content_type='application/pdf',
        )

    if as_download and disk_path is not None:
        return FileResponse(
            open(disk_path, 'rb'),
            as_attachment=True,
            filename=disk_path.name,
        )

    if not as_download and disk_path is not None and getattr(doc, 'van_ban_di_id', None):
        from van_ban.views import api_van_ban_di_preview
        return api_van_ban_di_preview(request, doc.van_ban_di_id)

    if as_download:
        word_html = ArchivalDocumentService.build_document_html(doc, for_word=True)
        filename = ArchivalDocumentService.safe_download_filename(doc.so_ky_hieu, 'doc')
        response = HttpResponse(word_html, content_type='application/msword; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    preview_html = ArchivalDocumentService.build_document_html(doc, for_word=False)
    return HttpResponse(preview_html, content_type='text/html; charset=utf-8')


def api_ho_so_van_ban_xem_truoc(request, van_ban_id):
    """Xem trước trực tiếp nội dung văn bản lưu trữ (PDF hoặc bản A4 Nghị định 30)."""
    return _render_van_ban_ban_hanh_response(van_ban_id, as_download=False)


def api_ho_so_van_ban_tai_ve(request, van_ban_id):
    """Tải về tệp văn bản lưu trữ (PDF gốc hoặc file Word .doc)."""
    return _render_van_ban_ban_hanh_response(van_ban_id, as_download=True)

@csrf_exempt
def api_ho_so_them_van_ban(request, ho_so_id):
    """Bổ sung văn bản vào hồ sơ."""
    try:
        hs = HoSoLuuTru.objects.get(pk=ho_so_id)
    except HoSoLuuTru.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy hồ sơ.'}, status=404)

    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        data = request.POST

    vb_id = data.get('van_ban_id')
    vb = VanBanBanHanh.objects.filter(pk=vb_id).first()
    if vb:
        old_hs = vb.ho_so
        vb.ho_so = hs
        vb.save()
        if old_hs and old_hs.pk != hs.pk:
            old_hs.so_luong_van_ban = VanBanBanHanh.objects.filter(ho_so=old_hs).count()
            old_hs.save(update_fields=['so_luong_van_ban'])
        hs.so_luong_van_ban = VanBanBanHanh.objects.filter(ho_so=hs).count()
        hs.save(update_fields=['so_luong_van_ban'])
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Bổ sung văn bản vào hồ sơ thành công!'})

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy văn bản yêu cầu.'}, status=404)

@csrf_exempt
def api_ho_so_xoa_van_ban(request, ho_so_id):
    """Gỡ văn bản khỏi hồ sơ."""
    try:
        hs = HoSoLuuTru.objects.get(pk=ho_so_id)
    except HoSoLuuTru.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy hồ sơ.'}, status=404)

    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        data = request.POST

    vb_id = data.get('van_ban_id')
    vb = VanBanBanHanh.objects.filter(pk=vb_id, ho_so=hs).first()
    if vb:
        vb.ho_so = None
        vb.save()
        hs.so_luong_van_ban = VanBanBanHanh.objects.filter(ho_so=hs).count()
        hs.save()
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã gỡ văn bản khỏi hồ sơ thành công!'})

    return JsonResponse({'thanh_cong': False, 'thong_bao': 'Văn bản không tồn tại trong hồ sơ.'}, status=404)

@csrf_exempt
def api_ho_so_nop_luu_tru(request, ho_so_id):
    """Nộp hồ sơ vào kho lưu trữ cơ quan."""
    try:
        hs = HoSoLuuTru.objects.get(pk=ho_so_id)
        hs.tinh_trang = 'DA_NOP_LUU_TRU'
        hs.save()
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã nộp hồ sơ vào kho lưu trữ cơ quan.'})
    except HoSoLuuTru.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy hồ sơ.'}, status=404)

@csrf_exempt
def api_ho_so_dong(request, ho_so_id):
    """Đóng hồ sơ lưu trữ."""
    try:
        hs = HoSoLuuTru.objects.get(pk=ho_so_id)
        hs.tinh_trang = 'DA_DONG'
        hs.save()
        return JsonResponse({'thanh_cong': True, 'thong_bao': 'Đã đóng hồ sơ lưu trữ thành công.'})
    except HoSoLuuTru.DoesNotExist:
        return JsonResponse({'thanh_cong': False, 'thong_bao': 'Không tìm thấy hồ sơ.'}, status=404)
