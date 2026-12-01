from django.db import models
from authentication.models import NguoiDung
from common.serializers import format_local_datetime

class ThongBao(models.Model):
    thong_bao_id = models.AutoField(primary_key=True)
    tieu_de = models.CharField(max_length=255, verbose_name="Tiêu đề")
    noi_dung = models.TextField(verbose_name="Nội dung")
    loai = models.CharField(max_length=50, default='Hệ thống')
    muc_do = models.CharField(max_length=50, default='Bình thường')
    nguoi_gui = models.ForeignKey(NguoiDung, on_delete=models.SET_NULL, null=True, blank=True, related_name='thong_bao_gui')
    nguoi_nhan = models.ForeignKey(NguoiDung, on_delete=models.CASCADE, null=True, blank=True, related_name='thong_bao_nhan')
    lien_ket = models.CharField(max_length=500, blank=True, null=True)
    ngay_tao = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'thong_bao'
        verbose_name = 'Thông báo'
        verbose_name_plural = 'Danh sách Thông báo'

    def __str__(self):
        return self.tieu_de

    def to_dict(self):
        formatted = format_local_datetime(self.ngay_tao, '%Y-%m-%d %H:%M:%S')
        return {
            'id': self.thong_bao_id,
            'thong_bao_id': self.thong_bao_id,
            'tieu_de': self.tieu_de,
            'noi_dung': self.noi_dung,
            'loai': self.loai,
            'muc_do': self.muc_do,
            'nguoi_gui': self.nguoi_gui.ho_va_ten if self.nguoi_gui else 'Hệ thống',
            'nguoi_nhan_id': self.nguoi_nhan_id,
            'ngay_tao': formatted,
            'thoi_gian': formatted,
            'lien_ket': self.lien_ket or '',
        }

class ThongBaoDaDoc(models.Model):
    thong_bao = models.ForeignKey(ThongBao, on_delete=models.CASCADE)
    nguoi_dung = models.ForeignKey(NguoiDung, on_delete=models.CASCADE)
    ngay_doc = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'thong_bao_da_doc'
        unique_together = ('thong_bao', 'nguoi_dung')
