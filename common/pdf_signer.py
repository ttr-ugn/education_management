"""
Education Management - PDF Digital Signing & Verification Engine
Module mô phỏng ký số số hóa và thẩm định tính toàn vẹn tài liệu theo Nghị định 30/2020/NĐ-CP.
"""

import hashlib
import io
import json
import math
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List
from django.utils import timezone
from common.serializers import format_local_datetime

_FONTS_REGISTERED = False
_FONT_REGULAR = "Helvetica"
_FONT_BOLD = "Helvetica-Bold"
_FONT_SERIF = "Times-Roman"
_FONT_SERIF_BOLD = "Times-Bold"


def _ensure_reportlab_fonts() -> Tuple[str, str, str, str]:
    """Đăng ký font Unicode tiếng Việt (Arial / Times New Roman trên Windows) một lần."""
    global _FONTS_REGISTERED, _FONT_REGULAR, _FONT_BOLD, _FONT_SERIF, _FONT_SERIF_BOLD
    if _FONTS_REGISTERED:
        return _FONT_REGULAR, _FONT_BOLD, _FONT_SERIF, _FONT_SERIF_BOLD
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        candidates = [
            ("AppArial", font_dir / "arial.ttf"),
            ("AppArialBold", font_dir / "arialbd.ttf"),
            ("AppTimes", font_dir / "times.ttf"),
            ("AppTimesBold", font_dir / "timesbd.ttf"),
        ]
        loaded = {}
        for name, path in candidates:
            if path.is_file():
                pdfmetrics.registerFont(TTFont(name, str(path)))
                loaded[name] = name
        _FONT_REGULAR = loaded.get("AppArial", "Helvetica")
        _FONT_BOLD = loaded.get("AppArialBold", _FONT_REGULAR)
        _FONT_SERIF = loaded.get("AppTimes", _FONT_REGULAR)
        _FONT_SERIF_BOLD = loaded.get("AppTimesBold", _FONT_BOLD)
    except Exception:
        pass
    _FONTS_REGISTERED = True
    return _FONT_REGULAR, _FONT_BOLD, _FONT_SERIF, _FONT_SERIF_BOLD


class DigitalSignatureMetadata:
    """Đối tượng lưu trữ thông tin chứng thư số và dấu thời gian ký điện tử"""
    def __init__(
        self,
        signer_name: str,
        signer_title: str,
        organization: str,
        timestamp: Optional[datetime] = None,
        cert_serial: Optional[str] = None,
        x_coord: float = 400.0,
        y_coord: float = 650.0,
        page_number: int = 1
    ):
        self.signer_name = signer_name
        self.signer_title = signer_title
        self.organization = organization
        self.timestamp = timestamp or timezone.localtime()
        self.cert_serial = cert_serial or self._generate_cert_serial()
        self.x_coord = x_coord
        self.y_coord = y_coord
        self.page_number = page_number

    def _generate_cert_serial(self) -> str:
        raw = f"{self.signer_name}:{self.organization}:{self.timestamp.isoformat()}"
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16].upper()

    def to_dict(self) -> Dict[str, Any]:
        return {
            'signer_name': self.signer_name,
            'signer_title': self.signer_title,
            'organization': self.organization,
            'timestamp': format_local_datetime(self.timestamp, '%Y-%m-%d %H:%M:%S'),
            'cert_serial': self.cert_serial,
            'x_coord': self.x_coord,
            'y_coord': self.y_coord,
            'page_number': self.page_number,
        }


class PDFSignerService:
    """
    Dịch vụ ký số văn bản điện tử và thẩm định tính toàn vẹn checksum tệp tin.
    """

    @staticmethod
    def calculate_file_hash(file_path: str) -> Optional[str]:
        """
        Tính toán chuỗi băm mật mã SHA-256 của tệp tài liệu.
        """
        if not os.path.exists(file_path):
            return None
        
        hasher = hashlib.sha256()
        with open(file_path, 'rb') as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @staticmethod
    def calculate_text_hash(content: str) -> str:
        """
        Tính toán chuỗi băm SHA-256 từ chuỗi nội dung văn bản.
        """
        return hashlib.sha256(content.encode('utf-8')).hexdigest()

    @classmethod
    def apply_digital_signature(
        cls,
        document_id: int,
        signer_name: str,
        signer_title: str,
        organization: str = "Sở Giáo dục và Đào tạo TP. Đà Nẵng",
        x: float = 400.0,
        y: float = 650.0,
        file_path: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Thực hiện gắn chứng thư số điện tử vào văn bản đi.
        """
        sig_meta = DigitalSignatureMetadata(
            signer_name=signer_name,
            signer_title=signer_title,
            organization=organization,
            x_coord=x,
            y_coord=y
        )
        file_checksum = cls.calculate_file_hash(file_path) if file_path else cls.calculate_text_hash(f"DOC-{document_id}")

        result = {
            'success': True,
            'document_id': document_id,
            'signature': sig_meta.to_dict(),
            'file_checksum': file_checksum,
            'signed_at': format_local_datetime(sig_meta.timestamp, '%Y-%m-%d %H:%M:%S'),
            'stamp_image': '/static/assets/img/seal-sgddt-signed.png',
            'status': 'VALID',
            'message': f"Đã hoàn tất ký số điện tử bởi {signer_name} ({signer_title})"
        }
        return result

    @classmethod
    def verify_signature_integrity(
        cls,
        original_checksum: str,
        current_file_path: str
    ) -> Tuple[bool, str]:
        """
        Kiểm tra văn bản có bị thay đổi hoặc giả mạo sau khi ký số hay không.
        """
        if not original_checksum:
            return False, "Thiếu mã băm chứng thực ban đầu để đối chiếu."
        
        current_hash = cls.calculate_file_hash(current_file_path)
        if not current_hash:
            return False, "Không tìm thấy tệp tin hiện tại trên hệ thống lưu trữ."

        if current_hash.lower() == original_checksum.lower():
            return True, "Chữ ký số hợp lệ và toàn vẹn. Tài liệu không bị chỉnh sửa sau khi ký."
        else:
            return False, "CẢNH BÁO: Mã băm tài liệu không trùng khớp! Tệp có dấu hiệu bị thay đổi sau khi ký."

    @staticmethod
    def _draw_arc_text(
        c,
        text: str,
        cx: float,
        cy: float,
        radius: float,
        center_angle_deg: float,
        span_deg: float,
        font_name: str,
        font_size: float,
        top_half: bool = True,
    ) -> None:
        """Vẽ từng ký tự uốn cong theo cung tròn của con dấu mộc đỏ."""
        if not text:
            return
        chars = list(text)
        n = len(chars)
        step = span_deg / max(n - 1, 1) if n > 1 else 0.0
        c.setFont(font_name, font_size)
        for idx, ch in enumerate(chars):
            offset = (idx - (n - 1) / 2.0) * step
            theta_deg = (center_angle_deg - offset) if top_half else (center_angle_deg + offset)
            theta_rad = math.radians(theta_deg)
            x = cx + radius * math.cos(theta_rad)
            y = cy + radius * math.sin(theta_rad)
            rot = (theta_deg - 90.0) if top_half else (theta_deg - 270.0)
            c.saveState()
            c.translate(x, y)
            c.rotate(rot)
            c.drawCentredString(0, -font_size * 0.35, ch)
            c.restoreState()

    @classmethod
    def _build_stamp_overlay(
        cls,
        page_w: float,
        page_h: float,
        *,
        signer_name: str,
        sign_time_str: str,
        include_signature: bool = True,
        include_red_seal: bool = True,
        so_ky_hieu: str = '',
        ngay_ban_hanh_str: str = '',
    ) -> bytes:
        """Tạo lớp PDF vector trong suốt chứa Khung Chữ ký số điện tử và Dấu mộc đỏ cơ quan."""
        from reportlab.pdfgen import canvas
        from reportlab.lib.colors import Color

        font_reg, font_bold, _, _ = _ensure_reportlab_fonts()
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(page_w, page_h))

        box_w = min(200.0, max(150.0, page_w * 0.34))
        box_h = 74.0 if so_ky_hieu else 64.0
        box_x = max(24.0, page_w - box_w - 26.0)
        box_y = 26.0

        if include_signature:
            c.saveState()
            c.setFillColor(Color(0.996, 0.949, 0.949, alpha=0.90))
            c.setStrokeColor(Color(0.863, 0.149, 0.149, alpha=0.95))
            c.setLineWidth(1.2)
            c.roundRect(box_x, box_y, box_w, box_h, 5.0, stroke=1, fill=1)

            c.setFillColor(Color(0.725, 0.110, 0.110, alpha=1.0))
            c.setFont(font_bold, 8.2)
            c.drawString(box_x + 8.0, box_y + box_h - 14.0, "KÝ SỐ BỞI: SỞ GIÁO DỤC VÀ ĐÀO TẠO")

            c.setStrokeColor(Color(0.95, 0.65, 0.65, alpha=0.9))
            c.setLineWidth(0.6)
            c.line(box_x + 8.0, box_y + box_h - 18.0, box_x + box_w - 8.0, box_y + box_h - 18.0)

            c.setFillColor(Color(0.498, 0.114, 0.114, alpha=1.0))
            c.setFont(font_reg, 7.2)
            lines = [
                f"Người ký: {signer_name}",
                "Cơ quan: Sở GD&ĐT TP. Đà Nẵng",
                f"Ngày ký: {sign_time_str}",
            ]
            if so_ky_hieu:
                bh_txt = f" ({ngay_ban_hanh_str})" if ngay_ban_hanh_str else ""
                lines.append(f"Số BH: {so_ky_hieu}{bh_txt}")

            y_cursor = box_y + box_h - 29.0
            for idx, line in enumerate(lines):
                if so_ky_hieu and idx == len(lines) - 1:
                    c.setFont(font_bold, 7.2)
                c.drawString(box_x + 8.0, y_cursor, line[:48])
                y_cursor -= 10.5
            c.restoreState()

        if include_red_seal:
            seal_r = 40.0
            cx = max(seal_r + 12.0, min(box_x - 6.0 if include_signature else page_w - seal_r - 36.0, page_w - seal_r - 12.0))
            cy = max(seal_r + 14.0, min(box_y + box_h - 8.0 if include_signature else 72.0, page_h - seal_r - 14.0))

            c.saveState()
            red_ink = Color(0.84, 0.10, 0.10, alpha=0.86)
            c.setStrokeColor(red_ink)
            c.setFillColor(red_ink)

            c.setLineWidth(2.0)
            c.circle(cx, cy, seal_r, stroke=1, fill=0)
            c.setLineWidth(0.7)
            c.circle(cx, cy, seal_r - 3.2, stroke=1, fill=0)
            c.setLineWidth(0.9)
            c.circle(cx, cy, 24.5, stroke=1, fill=0)

            cls._draw_arc_text(c, "U.B.N.D TP. ĐÀ NẴNG", cx, cy, 31.2, 90.0, 128.0, font_bold, 5.8, top_half=True)
            cls._draw_arc_text(c, "* SỞ GIÁO DỤC VÀ ĐÀO TẠO *", cx, cy, 31.2, 270.0, 146.0, font_bold, 5.2, top_half=False)

            c.setFont(font_bold, 6.8)
            c.drawCentredString(cx, cy + 5.5, "SỞ GD&ĐT")
            c.setFont(font_bold, 6.2)
            c.drawCentredString(cx, cy - 3.5, "ĐÀ NẴNG")
            if so_ky_hieu:
                c.setFont(font_bold, 5.0)
                c.drawCentredString(cx, cy - 12.5, "ĐÃ BAN HÀNH")
            c.restoreState()

        c.save()
        return buf.getvalue()

    @classmethod
    def generate_signed_stamped_pdf(
        cls,
        *,
        output_pdf_path: Path,
        source_pdf_path: Optional[Path] = None,
        fallback_title: str = '',
        fallback_so_ky_hieu: str = '',
        fallback_loai_van_ban: str = 'Công văn',
        fallback_don_vi: str = 'Văn phòng Sở',
        fallback_paragraphs: Optional[List[str]] = None,
        signer_name: str = 'Lê Thị Bích Thuận',
        sign_time_str: str = '',
        include_signature: bool = True,
        include_red_seal: bool = True,
        so_ky_hieu: str = '',
        ngay_ban_hanh_str: str = '',
    ) -> Path:
        """Tạo tệp PDF hoàn chỉnh có gắn khung Chữ ký số điện tử và Dấu mộc đỏ lên trang 1 và trang cuối."""
        from pypdf import PdfReader, PdfWriter
        from reportlab.pdfgen import canvas
        from reportlab.lib.pagesizes import A4

        output_pdf_path.parent.mkdir(parents=True, exist_ok=True)
        font_reg, font_bold, font_serif, font_serif_bold = _ensure_reportlab_fonts()

        reader = None
        if source_pdf_path and source_pdf_path.is_file() and source_pdf_path.suffix.lower() == '.pdf':
            try:
                candidate_reader = PdfReader(str(source_pdf_path))
                if len(candidate_reader.pages) > 0:
                    reader = candidate_reader
            except Exception:
                reader = None

        if reader is None:
            # Sinh PDF A4 chuẩn từ đoạn trích xuất DOCX/TXT hoặc tóm tắt văn bản
            base_buf = io.BytesIO()
            c = canvas.Canvas(base_buf, pagesize=A4)
            w, h = A4
            c.setFont(font_serif_bold, 12)
            c.drawCentredString(w * 0.28, h - 55, "SỞ GIÁO DỤC VÀ ĐÀO TẠO")
            c.setFont(font_serif, 11)
            c.drawCentredString(w * 0.28, h - 72, f"Số: {fallback_so_ky_hieu or '.../SGDĐT'}")
            c.setFont(font_serif_bold, 11.5)
            c.drawCentredString(w * 0.72, h - 55, "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM")
            c.setFont(font_serif_bold, 11.5)
            c.drawCentredString(w * 0.72, h - 72, "Độc lập - Tự do - Hạnh phúc")

            c.setFont(font_serif_bold, 14)
            c.drawCentredString(w / 2.0, h - 120, (fallback_loai_van_ban or "VĂN BẢN").upper())
            c.setFont(font_serif_bold, 12)
            c.drawCentredString(w / 2.0, h - 140, (fallback_title or "Dự thảo văn bản")[:90])

            y = h - 180
            paras = fallback_paragraphs or [
                fallback_title or "Nội dung văn bản điều hành của Sở Giáo dục và Đào tạo TP. Đà Nẵng.",
                f"Đơn vị chủ trì soạn thảo: {fallback_don_vi or 'Văn phòng Sở'}.",
            ]
            c.setFont(font_serif, 11.5)
            for p in paras[:35]:
                words = str(p).split()
                line_buf = []
                for wd in words:
                    line_buf.append(wd)
                    if len(" ".join(line_buf)) > 82:
                        c.drawString(62, y, " ".join(line_buf))
                        y -= 17
                        line_buf = []
                        if y < 120:
                            c.showPage()
                            c.setFont(font_serif, 11.5)
                            y = h - 60
                if line_buf:
                    c.drawString(62, y, " ".join(line_buf))
                    y -= 20
                if y < 120:
                    c.showPage()
                    c.setFont(font_serif, 11.5)
                    y = h - 60
            c.save()
            base_buf.seek(0)
            reader = PdfReader(base_buf)

        writer = PdfWriter()
        num_pages = len(reader.pages)
        target_pages = {0}
        if num_pages > 1:
            target_pages.add(num_pages - 1)

        overlay_cache: Dict[Tuple[float, float], Any] = {}
        for idx, page in enumerate(reader.pages):
            if idx in target_pages:
                pw = float(page.mediabox.width)
                ph = float(page.mediabox.height)
                key = (round(pw, 2), round(ph, 2))
                if key not in overlay_cache:
                    ov_bytes = cls._build_stamp_overlay(
                        pw,
                        ph,
                        signer_name=signer_name,
                        sign_time_str=sign_time_str or format_local_datetime(timezone.localtime(), '%d/%m/%Y %H:%M:%S'),
                        include_signature=include_signature,
                        include_red_seal=include_red_seal,
                        so_ky_hieu=so_ky_hieu,
                        ngay_ban_hanh_str=ngay_ban_hanh_str,
                    )
                    overlay_cache[key] = PdfReader(io.BytesIO(ov_bytes)).pages[0]
                page.merge_page(overlay_cache[key])
            writer.add_page(page)

        with open(output_pdf_path, 'wb') as out_f:
            writer.write(out_f)
        return output_pdf_path
