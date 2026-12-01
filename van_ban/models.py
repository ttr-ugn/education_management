from django.db import models
from django.conf import settings
from authentication.models import NguoiDung
from common.serializers import format_local_datetime
from common.validators import resolve_stored_media_path

class VanBanDi(models.Model):
    TRANG_THAI_CHOICES = [
        ('CHO_VAN_THU_KIEM_TRA', 'Chờ Văn thư kiểm tra'),
        ('VAN_THU_TRA_LAI', 'Văn thư trả lại'),
        ('CHO_LANH_DAO_KY', 'Chờ Lãnh đạo ký'),
        ('LANH_DAO_TRA_LAI', 'Lãnh đạo trả lại'),
        ('DA_KY_CHO_BAN_HANH', 'Đã ký chờ ban hành'),
        ('DA_BAN_HANH', 'Đã ban hành'),
    ]

    van_ban_id = models.AutoField(primary_key=True)
    so_ky_hieu = models.CharField(max_length=100, blank=True, null=True, verbose_name="Số ký hiệu")
    trich_yeu = models.TextField(verbose_name="Trích yếu")
    loai_van_ban = models.CharField(max_length=100, verbose_name="Loại văn bản")
    do_khan = models.CharField(max_length=50, default='Bình thường', verbose_name="Độ khẩn")
    don_vi_soan_thao = models.CharField(max_length=255, verbose_name="Đơn vị soạn thảo")
    noi_nhan = models.CharField(max_length=255, verbose_name="Nơi nhận")
    noi_dung_tom_tat = models.TextField(blank=True, null=True, verbose_name="Nội dung tóm tắt")
    file_goc_path = models.CharField(max_length=500, blank=True, null=True, verbose_name="Đường dẫn file gốc")
    file_goc_ten = models.CharField(max_length=255, blank=True, null=True, verbose_name="Tên file gốc")
    file_goc_dung_luong = models.CharField(max_length=50, blank=True, null=True, verbose_name="Dung lượng file")
    file_da_ky_path = models.CharField(max_length=500, blank=True, null=True, verbose_name="File đã ký")
    file_da_ky_ten = models.CharField(max_length=255, blank=True, null=True, verbose_name="Tên file đã ký")
    nguoi_soan = models.ForeignKey(NguoiDung, on_delete=models.CASCADE, related_name='van_ban_soan', verbose_name="Người soạn")
    van_thu = models.ForeignKey(NguoiDung, on_delete=models.SET_NULL, null=True, blank=True, related_name='van_ban_van_thu')
    lanh_dao_ky = models.ForeignKey(NguoiDung, on_delete=models.SET_NULL, null=True, blank=True, related_name='van_ban_lanh_dao')
    lanh_dao_ky_ten = models.CharField(max_length=255, blank=True, null=True, verbose_name="Tên lãnh đạo ký")
    cong_viec = models.ForeignKey(
        'cong_viec.CongViec',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='van_ban_du_thao',
        verbose_name="Công việc liên kết",
    )
    trang_thai = models.CharField(max_length=50, choices=TRANG_THAI_CHOICES, default='CHO_VAN_THU_KIEM_TRA')
    y_kien_van_thu = models.TextField(blank=True, null=True, verbose_name="Ý kiến Văn thư")
    y_kien_lanh_dao = models.TextField(blank=True, null=True, verbose_name="Ý kiến Lãnh đạo")
    ky_so_trang = models.IntegerField(blank=True, null=True)
    ky_so_x = models.FloatField(blank=True, null=True)
    ky_so_y = models.FloatField(blank=True, null=True)
    thoi_gian_ky = models.DateTimeField(blank=True, null=True)
    ngay_tao = models.DateTimeField(auto_now_add=True)
    ngay_trinh_van_thu = models.DateTimeField(blank=True, null=True)
    ngay_trinh_lanh_dao = models.DateTimeField(blank=True, null=True)
    ngay_ban_hanh = models.DateTimeField(blank=True, null=True)

    class Meta:
        db_table = 'van_ban_di'
        verbose_name = 'Văn bản đi'
        verbose_name_plural = 'Danh sách Văn bản đi'

    def __str__(self):
        return f"{self.so_ky_hieu or 'Dự thảo'} - {self.trich_yeu[:40]}"

    def to_dict(self):
        author_name = self.nguoi_soan.ho_va_ten if self.nguoi_soan else 'Nguyễn Văn Nam'
        leader_name = self.lanh_dao_ky_ten or (self.lanh_dao_ky.ho_va_ten if self.lanh_dao_ky else 'Lãnh đạo Sở')
        formatted_date = format_local_datetime(self.ngay_tao, '%Y-%m-%d %H:%M:%S')
        goc_exists = resolve_stored_media_path(self.file_goc_path) is not None
        da_ky_exists = resolve_stored_media_path(self.file_da_ky_path) is not None

        attachments = []
        if self.file_da_ky_ten or da_ky_exists:
            attachments.append({
                'ten_tep': self.file_da_ky_ten or (self.file_goc_ten or 'van_ban_da_ky.pdf'),
                'dung_luong': self.file_goc_dung_luong or 'Tệp đính kèm',
                'loai': 'da_ky',
                'download_url': f'/api/van-ban-di/{self.van_ban_id}/download?type=da_ky',
            })
        if self.file_goc_ten or goc_exists:
            media_prefix = settings.MEDIA_URL.rstrip('/') + '/'
            media_url = self.file_goc_path if (self.file_goc_path or '').startswith(media_prefix) else ''
            attachments.append({
                'ten_tep': self.file_goc_ten or 'DuThao.docx',
                'dung_luong': self.file_goc_dung_luong or 'Tệp đính kèm',
                'loai': 'goc',
                'media_url': media_url,
                'download_url': f'/api/van-ban-di/{self.van_ban_id}/download?type=goc',
            })

        history_items = [
            {
                'hanh_dong': ls.hanh_dong,
                'trang_thai_truoc': ls.trang_thai_truoc or '',
                'trang_thai_sau': ls.trang_thai_sau,
                'noi_dung': ls.noi_dung or '',
                'nguoi_thuc_hien': ls.nguoi_thuc_hien.ho_va_ten if ls.nguoi_thuc_hien else 'Cán bộ',
                'thoi_gian': format_local_datetime(ls.thoi_gian, '%d/%m/%Y %H:%M'),
            }
            for ls in self.lich_su.all().order_by('-thoi_gian')
        ]

        return {
            'id': self.van_ban_id,
            'van_ban_id': self.van_ban_id,
            'so_ky_hieu': self.so_ky_hieu or '',
            'trich_yeu': self.trich_yeu,
            'loai_van_ban': self.loai_van_ban,
            'do_khan': self.do_khan,
            'don_vi_soan_thao': self.don_vi_soan_thao or 'Phòng Giáo dục Trung học',
            'noi_nhan': self.noi_nhan,
            'noi_dung_tom_tat': self.noi_dung_tom_tat or '',
            'trang_thai': self.trang_thai,
            'nguoi_soan_ten': author_name,
            'nguoi_soan_thao': author_name,
            'nguoi_soan_id': self.nguoi_soan_id,
            'lanh_dao_ky': leader_name,
            'lanh_dao_ky_ten': leader_name,
            'ngay_tao': formatted_date,
            'ngay_soan': formatted_date,
            'file_goc_ten': self.file_goc_ten or '',
            'file_goc_url': f'/api/van-ban-di/{self.van_ban_id}/download?type=goc' if (self.file_goc_ten or goc_exists) else '',
            'file_goc_dung_luong': self.file_goc_dung_luong or '',
            'file_da_ky_ten': self.file_da_ky_ten or '',
            'co_file_da_ky': bool(da_ky_exists or self.file_da_ky_ten),
            'co_file_goc': bool(goc_exists or self.file_goc_ten),
            'tep_dinh_kem': attachments,
            'lich_su': history_items,
            'cong_viec_id': self.cong_viec_id,
            'cong_viec_ten': self.cong_viec.ten_cong_viec if self.cong_viec else '',
            'ly_do_chinh_sua': (
                (
                    (self.y_kien_lanh_dao if self.trang_thai == 'LANH_DAO_TRA_LAI' else self.y_kien_van_thu)
                    or self.y_kien_lanh_dao
                    or self.y_kien_van_thu
                    or ''
                )
                if self.trang_thai in ('VAN_THU_TRA_LAI', 'LANH_DAO_TRA_LAI')
                else ''
            ),
        }

class LichSuXuLyVanBan(models.Model):
    van_ban = models.ForeignKey(VanBanDi, on_delete=models.CASCADE, related_name='lich_su')
    nguoi_thuc_hien = models.ForeignKey(NguoiDung, on_delete=models.CASCADE)
    hanh_dong = models.CharField(max_length=255)
    trang_thai_truoc = models.CharField(max_length=100, blank=True, null=True)
    trang_thai_sau = models.CharField(max_length=100)
    noi_dung = models.TextField(blank=True, null=True)
    thoi_gian = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'lich_su_xu_ly_van_ban'

class VanBanDen(models.Model):
    van_ban_id = models.AutoField(primary_key=True)
    so_den = models.IntegerField(blank=True, null=True)
    so_ky_hieu = models.CharField(max_length=100)
    co_quan_ban_hanh = models.CharField(max_length=255)
    ngay_ban_hanh = models.DateField(blank=True, null=True)
    ngay_den = models.DateField(blank=True, null=True)
    trich_yeu = models.TextField()
    loai_van_ban = models.CharField(max_length=100)
    do_khan = models.CharField(max_length=50, default='Bình thường')
    do_mat = models.CharField(max_length=50, default='Thường')
    nguoi_chi_dao = models.ForeignKey(NguoiDung, on_delete=models.SET_NULL, null=True, blank=True, related_name='vb_den_chi_dao')
    nguoi_chu_tri = models.ForeignKey(NguoiDung, on_delete=models.SET_NULL, null=True, blank=True, related_name='vb_den_chu_tri')
    trang_thai = models.CharField(max_length=50, default='CHO_TIEP_NHAN')
    han_xu_ly = models.DateField(blank=True, null=True)
    noi_dung_chi_dao = models.TextField(blank=True, null=True)
    tep_dinh_kem_path = models.CharField(max_length=500, blank=True, null=True)
    tep_dinh_kem_ten = models.CharField(max_length=255, blank=True, null=True)
    tep_dinh_kem_dung_luong = models.CharField(max_length=50, blank=True, null=True)

    class Meta:
        db_table = 'van_ban_den'
        verbose_name = 'Văn bản đến'
        verbose_name_plural = 'Danh sách Văn bản đến'

    def to_dict(self):
        has_file = resolve_stored_media_path(self.tep_dinh_kem_path) is not None or bool(self.tep_dinh_kem_ten)
        attachments = []
        if has_file:
            attachments.append({
                'ten_tep': self.tep_dinh_kem_ten or f'van_ban_den_{self.van_ban_id}.pdf',
                'dung_luong': self.tep_dinh_kem_dung_luong or 'Tệp đính kèm',
                'media_url': self.tep_dinh_kem_path if (self.tep_dinh_kem_path or '').startswith('/media/') else '',
                'download_url': f'/api/van-ban-den/{self.van_ban_id}/download',
            })

        return {
            'id': self.van_ban_id,
            'van_ban_id': self.van_ban_id,
            'so_den': f"{self.so_den:02d}/VBD" if isinstance(self.so_den, int) else (self.so_den or ''),
            'so_ky_hieu': self.so_ky_hieu,
            'co_quan_ban_hanh': self.co_quan_ban_hanh,
            'co_quan_gui': self.co_quan_ban_hanh,
            'ngay_ban_hanh': self.ngay_ban_hanh.strftime('%Y-%m-%d') if self.ngay_ban_hanh else '',
            'ngay_den': self.ngay_den.strftime('%Y-%m-%d') if self.ngay_den else '',
            'trich_yeu': self.trich_yeu,
            'loai_van_ban': self.loai_van_ban,
            'do_khan': self.do_khan,
            'do_mat': self.do_mat,
            'nguoi_chi_dao_ten': self.nguoi_chi_dao.ho_va_ten if self.nguoi_chi_dao else '',
            'nguoi_phan_cong': self.nguoi_chi_dao.ho_va_ten if self.nguoi_chi_dao else '',
            'nguoi_chu_tri_ten': self.nguoi_chu_tri.ho_va_ten if self.nguoi_chu_tri else '',
            'chuyen_vien_xu_ly': self.nguoi_chu_tri.ho_va_ten if self.nguoi_chu_tri else '',
            'trang_thai': self.trang_thai,
            'han_xu_ly': self.han_xu_ly.strftime('%Y-%m-%d') if self.han_xu_ly else '',
            'noi_dung_chi_dao': self.noi_dung_chi_dao or '',
            'tep_dinh_kem': attachments,
            'co_tep_dinh_kem': has_file,
        }
