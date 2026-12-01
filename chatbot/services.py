"""
Education Management - AI Chatbot & Template Assistant Service Layer (Chatbot)
Chịu trách nhiệm nhận diện ý định (Intent Classification), tìm kiếm kho lưu trữ văn bản & mẫu biểu,
và cung cấp nội dung xem trước trực quan (A4 Document Preview) theo chuẩn Nghị định 30/2020/NĐ-CP.
"""

import json
import re
import unicodedata
from datetime import datetime
from typing import Optional, Dict, Any, Tuple, List
from django.db.models import Q

from chatbot.models import MauVanBan, LichSuChat
from van_ban.models import VanBanDi, VanBanDen
from ho_so.models import HoSoLuuTru, VanBanBanHanh
from ho_so.services import ArchivalDocumentService
from authentication.models import NguoiDung
from common.security import sanitize_input_text
from common.serializers import format_local_datetime
from common.validators import resolve_stored_media_path


class IntentType:
    """Các nhóm ý định của người dùng khi trò chuyện với trợ lý ảo"""
    TIM_MAU = 'TIM_MAU'
    TRA_CUU_KHO = 'TRA_CUU_KHO'
    HOI_THE_THUC = 'HOI_THE_THUC'
    HOI_QUY_TRINH = 'HOI_QUY_TRINH'
    HOI_KY_SO = 'HOI_KY_SO'
    SOAN_VAN_BAN = 'SOAN_VAN_BAN'
    CHAO_HOI = 'CHAO_HOI'
    MAC_DINH = 'MAC_DINH'


class ChatbotNLPService:
    """
    Bộ máy nhận diện ngôn ngữ tự nhiên, truy vấn kho lưu trữ văn bản và sinh bản xem trước.
    """

    INTENT_KEYWORDS = {
        IntentType.CHAO_HOI: [
            'xin chào', 'chào bạn', 'hello', 'hi bot', 'bạn là ai', 'giúp gì', 'chức năng', 'xin chao'
        ],
        IntentType.HOI_THE_THUC: [
            'thể thức', 'nghị định 30', 'căn lề', 'phông chữ', 'cỡ chữ', 'số ký hiệu', 'tiêu ngữ',
            'khoảng cách dòng', 'quy chuẩn'
        ],
        IntentType.HOI_QUY_TRINH: [
            'quy trình', 'trình ký', 'phê duyệt', 'vào sổ', 'ban hành', 'thu hồi', 'luân chuyển',
            'các bước'
        ],
        IntentType.HOI_KY_SO: [
            'chữ ký số', 'ký số', 'con dấu', 'chứng thư', 'văn thư đóng dấu', 'xác thực', 'sha-256'
        ],
        IntentType.SOAN_VAN_BAN: [
            'soạn thảo', 'viết giúp', 'tạo dự thảo', 'khởi tạo văn bản'
        ],
        IntentType.TIM_MAU: [
            'mẫu', 'biểu mẫu', 'tải mẫu', 'quyết định', 'kế hoạch', 'tờ trình', 'thông báo', 
            'hướng dẫn', 'khen thưởng', 'kinh phí', 'biên bản', 'báo cáo', 'phòng máy',
            'tuyển sinh', 'nghỉ lễ', 'giao ban', 'thi đua', 'đầu tư'
        ],
        IntentType.TRA_CUU_KHO: [
            'tìm văn bản', 'tra cứu', 'kho lưu trữ', 'tìm file', 'xem văn bản', 'văn bản số',
            'tìm kiếm', 'hồ sơ', 'dự thảo', 'văn bản đi', 'văn bản đến'
        ],
    }

    @classmethod
    def classify_intent(cls, message: str) -> str:
        """
        Phân loại ý định của câu hỏi dựa trên phân tích tập từ khóa hành chính.
        """
        lower_msg = message.lower().strip()

        # Nhận diện chào hỏi thuần túy (tránh nhầm lẫn với cụm nội dung văn bản như "Xin chào Đà Nẵng")
        doc_context_words = [
            'đà nẵng', 'dự án', 'kế hoạch', 'quyết định', 'công văn', 'thông tư',
            'nghị định', 'tờ trình', 'văn bản', 'tệp', 'file', 'hồ sơ', 'mẫu',
            'truyền thông', 'tuyển sinh', 'giáo dục'
        ]
        has_doc_context = any(dw in lower_msg for dw in doc_context_words)
        if not has_doc_context:
            for kw in cls.INTENT_KEYWORDS[IntentType.CHAO_HOI]:
                if kw in lower_msg:
                    return IntentType.CHAO_HOI

        for intent, keywords in cls.INTENT_KEYWORDS.items():
            if intent == IntentType.CHAO_HOI:
                continue
            for kw in keywords:
                if kw in lower_msg:
                    return intent

        return IntentType.MAC_DINH

    @classmethod
    def search_templates(cls, query: str, limit: int = 4) -> List[MauVanBan]:
        """
        Tìm kiếm các mẫu văn bản liên quan trong kho mẫu văn bản hành chính của Sở GD&ĐT.
        """
        keywords = [k.strip() for k in query.lower().split() if len(k.strip()) >= 2]
        if not keywords:
            return list(MauVanBan.objects.all().order_by('-luot_xem')[:limit])

        q_obj = Q()
        for kw in keywords:
            q_obj |= Q(ten_mau__icontains=kw) | Q(loai_van_ban__icontains=kw) | Q(linh_vuc__icontains=kw)

        matches = list(MauVanBan.objects.filter(q_obj).order_by('-luot_xem'))
        matches.sort(
            key=lambda m: sum(1 for kw in keywords if kw in m.ten_mau.lower() or kw in m.loai_van_ban.lower()),
            reverse=True
        )
        if not matches:
            matches = list(MauVanBan.objects.all().order_by('-luot_xem')[:limit])
        return matches[:limit]

    @classmethod
    def generate_van_ban_di_html(cls, vb: VanBanDi) -> str:
        """Sinh mã HTML xem trước cho Văn bản đi (nhúng tệp thật nếu có hoặc mẫu A4 Nghị định 30)."""
        import html as html_lib
        resolved_real = resolve_stored_media_path(vb.file_da_ky_path) or resolve_stored_media_path(vb.file_goc_path)
        so_hieu = vb.so_ky_hieu or f"Dự thảo số {vb.van_ban_id}"
        if resolved_real is not None:
            preview_url = f"/api/van-ban-di/{vb.van_ban_id}/preview"
            download_url = f"/api/van-ban-di/{vb.van_ban_id}/download"
            file_label = html_lib.escape(vb.file_da_ky_ten or vb.file_goc_ten or resolved_real.name)
            return f"""
<div class="vb-container" style="padding: 16px;">
  <div style="margin-bottom: 14px; padding: 12px 16px; background: #e0f2fe; border: 1px solid #7dd3fc; border-radius: 8px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
    <div>
      <b>{html_lib.escape(so_hieu)}</b> — {html_lib.escape(vb.trich_yeu)}<br>
      <small style="color: #0369a1;">Tệp đính kèm thật: <b>{file_label}</b></small>
    </div>
    <div style="display: flex; gap: 8px;">
      <a href="{preview_url}" target="_blank" style="padding: 6px 12px; background: #0284c7; color: #fff; text-decoration: none; border-radius: 6px; font-size: 12px; font-weight: 600;">Mở toàn màn hình</a>
      <a href="{download_url}" download style="padding: 6px 12px; background: #0f172a; color: #fff; text-decoration: none; border-radius: 6px; font-size: 12px; font-weight: 600;">Tải về</a>
    </div>
  </div>
  <iframe src="{preview_url}" style="width: 100%; height: 740px; border: 1px solid #cbd5e1; border-radius: 8px; background: #fff;"></iframe>
</div>
"""

        ngay_str = vb.ngay_ban_hanh.strftime("ngày %d tháng %m năm %Y") if vb.ngay_ban_hanh else (
            vb.ngay_tao.strftime("ngày %d tháng %m năm %Y") if vb.ngay_tao else "ngày ... tháng ... năm 2026"
        )
        noi_nhan_list = [f"- {n.strip()};" for n in (vb.noi_nhan or "Như trên").split(',') if n.strip()]
        noi_nhan_html = "<br>".join(noi_nhan_list) or "- Như trên;<br>- Lưu: VT."
        lanh_dao = vb.lanh_dao_ky_ten or (vb.lanh_dao_ky.ho_va_ten if vb.lanh_dao_ky else 'Lãnh đạo Sở')

        da_ky = vb.trang_thai in ('DA_KY_CHO_BAN_HANH', 'DA_BAN_HANH')
        sign_box = f"""
        <div style="margin: 10px 0; padding: 6px 14px; display: inline-block; border: 2px dashed #16a34a; border-radius: 6px; background: #f0fdf4; color: #166534; font-size: 11pt; font-weight: bold; text-align: left;">
          [ĐÃ KÝ SỐ ĐIỆN TỬ]<br>
          <span style="font-size: 9.5pt; font-weight: normal; color: #15803d;">Cơ quan: Sở Giáo dục và Đào tạo TP. Đà Nẵng</span><br>
          <span style="font-size: 9pt; font-weight: normal; color: #4b5563;">Người ký: {lanh_dao}</span>
        </div>
        """ if da_ky else """<div class="vb-sign-space" style="height: 50px;"></div>"""

        return f"""
<div class="vb-container">
  <table class="vb-header-table">
    <tr>
      <td style="width: 45%; text-align: center; vertical-align: top;">
        <div class="vb-agency-parent">ỦY BAN NHÂN DÂN THÀNH PHỐ ĐÀ NẴNG</div>
        <div class="vb-agency-name">SỞ GIÁO DỤC VÀ ĐÀO TẠO</div>
        <div class="vb-line-short"></div>
        <div class="vb-doc-number">Số: {so_hieu}</div>
        <div class="vb-doc-excerpt">{vb.trich_yeu[:55]}...</div>
      </td>
      <td style="width: 55%; text-align: center; vertical-align: top;">
        <div class="vb-nation-title">CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</div>
        <div class="vb-motto">Độc lập - Tự do - Hạnh phúc</div>
        <div class="vb-line-medium"></div>
        <div class="vb-location-date">Đà Nẵng, {ngay_str}</div>
      </td>
    </tr>
  </table>

  <div class="vb-title-block">
    <div class="vb-title-type">{vb.loai_van_ban.upper()}</div>
    <div class="vb-subject">{vb.trich_yeu}</div>
  </div>

  <div class="vb-content">
    <p>{vb.noi_dung_tom_tat or vb.trich_yeu}</p>
    <p>Sở Giáo dục và Đào tạo đề nghị Thủ trưởng các cơ quan, đơn vị, trường học trực thuộc nghiên cứu, chỉ đạo và triển khai nghiêm túc các nhiệm vụ theo đúng nội dung và tiến độ kế hoạch.</p>
    <p>Trong quá trình tổ chức triển khai, nếu có vướng mắc phát sinh, các đơn vị kịp thời phản ánh về Sở Giáo dục và Đào tạo (qua {vb.don_vi_soan_thao or 'Văn phòng Sở'}) để được hướng dẫn phối hợp giải quyết.</p>
  </div>

  <table class="vb-footer-table" style="margin-top: 36px;">
    <tr>
      <td style="width: 50%; vertical-align: top;">
        <div class="vb-recipients-title">Nơi nhận:</div>
        <div class="vb-recipient-item">{noi_nhan_html}</div>
        <div class="vb-recipient-item">- Lưu: VT, {vb.don_vi_soan_thao or 'VP'}.</div>
      </td>
      <td style="width: 50%; text-align: center; vertical-align: top;">
        <div class="vb-sign-role">KT. GIÁM ĐỐC<br>PHÓ GIÁM ĐỐC</div>
        {sign_box}
        <div class="vb-sign-name">{lanh_dao}</div>
      </td>
    </tr>
  </table>
</div>
"""

    @classmethod
    def generate_van_ban_ban_hanh_preview_html(cls, doc: VanBanBanHanh) -> str:
        """Sinh HTML xem trước cho văn bản lưu trong Hồ sơ công việc (PDF gốc nhúng trực tiếp hoặc bản NĐ30)."""
        import html as html_lib
        media_url, disk_path, is_pdf = ArchivalDocumentService.resolve_attachment(doc.tep_dinh_kem)
        download_url = f"/api/ho-so/van-ban/{doc.van_ban_id}/tai-ve"
        hs_label = (
            f"{doc.ho_so.ma_ho_so} - {doc.ho_so.tieu_de}"
            if doc.ho_so else "Chưa phân vào hồ sơ cụ thể"
        )
        if disk_path is not None and is_pdf and media_url:
            return f"""
<div class="vb-container" style="padding: 16px;">
  <div style="margin-bottom: 14px; padding: 12px 16px; background: #e0f2fe; border: 1px solid #7dd3fc; border-radius: 8px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
    <div>
      <b>{html_lib.escape(doc.so_ky_hieu)}</b> — {html_lib.escape(doc.trich_yeu)}<br>
      <small style="color: #0369a1;">Hồ sơ lưu trữ: <b>{html_lib.escape(hs_label)}</b></small>
    </div>
    <div style="display: flex; gap: 8px;">
      <a href="{media_url}" target="_blank" style="padding: 6px 12px; background: #0284c7; color: #fff; text-decoration: none; border-radius: 6px; font-size: 12px; font-weight: 600;">Mở PDF gốc</a>
      <a href="{download_url}" download style="padding: 6px 12px; background: #0f172a; color: #fff; text-decoration: none; border-radius: 6px; font-size: 12px; font-weight: 600;">Tải về</a>
    </div>
  </div>
  <iframe src="{media_url}" style="width: 100%; height: 740px; border: 1px solid #cbd5e1; border-radius: 8px; background: #fff;"></iframe>
</div>
"""
        if disk_path is not None and doc.van_ban_di_id:
            return cls.generate_van_ban_di_html(doc.van_ban_di)
        return ArchivalDocumentService.build_document_html(doc, for_word=False)

    @classmethod
    def generate_ho_so_html(cls, hs: HoSoLuuTru) -> str:
        """Sinh HTML xem nhanh mục lục và các văn bản nằm trong một Hồ sơ tài liệu."""
        import html as html_lib
        docs = list(hs.van_ban.all().order_by('-ngay_ban_hanh', '-van_ban_id'))
        rows_html = "".join(
            f"""
            <tr>
              <td style="padding: 8px; border: 1px solid #cbd5e1; font-weight: 600; color: #003366;">{html_lib.escape(d.so_ky_hieu)}</td>
              <td style="padding: 8px; border: 1px solid #cbd5e1;">{html_lib.escape(d.trich_yeu)}</td>
              <td style="padding: 8px; border: 1px solid #cbd5e1;">{d.ngay_ban_hanh.strftime('%d/%m/%Y') if d.ngay_ban_hanh else ''}</td>
              <td style="padding: 8px; border: 1px solid #cbd5e1; text-align: center; white-space: nowrap;">
                <button type="button" onclick="window.showPreviewModal({d.van_ban_id}, 'van_ban_ban_hanh')" style="padding: 4px 8px; background: #0284c7; color: #fff; border: none; border-radius: 4px; cursor: pointer; font-size: 12px;">Xem</button>
                <a href="/api/ho-so/van-ban/{d.van_ban_id}/tai-ve" download style="padding: 4px 8px; background: #f1f5f9; color: #1e293b; border: 1px solid #cbd5e1; border-radius: 4px; text-decoration: none; font-size: 12px; margin-left: 4px;">Tải</a>
              </td>
            </tr>
            """
            for d in docs
        ) or '<tr><td colspan="4" style="padding: 16px; text-align: center; color: #64748b;">Hồ sơ hiện chưa có văn bản nào.</td></tr>'

        return f"""
<div class="vb-container" style="padding: 24px; font-family: Arial, sans-serif;">
  <div style="border-bottom: 2px solid #003366; padding-bottom: 12px; margin-bottom: 16px;">
    <div style="font-size: 12px; color: #0284c7; font-weight: 700; text-transform: uppercase;">Hồ sơ lưu trữ tài liệu</div>
    <h2 style="margin: 4px 0; color: #0f172a; font-size: 18px;">[{html_lib.escape(hs.ma_ho_so)}] {html_lib.escape(hs.tieu_de)}</h2>
    <div style="font-size: 13px; color: #475569;">
      Đơn vị: <b>{html_lib.escape(hs.don_vi)}</b> | Năm: <b>{hs.nam_tai_lieu}</b> | Thời hạn bảo quản: <b>{html_lib.escape(hs.thoi_han_bao_quan)}</b> | Số văn bản: <b>{len(docs)}</b>
    </div>
  </div>
  <table style="width: 100%; border-collapse: collapse; font-size: 13px;">
    <thead>
      <tr style="background: #f1f5f9;">
        <th style="padding: 8px; border: 1px solid #cbd5e1; text-align: left; width: 150px;">Số ký hiệu</th>
        <th style="padding: 8px; border: 1px solid #cbd5e1; text-align: left;">Trích yếu văn bản</th>
        <th style="padding: 8px; border: 1px solid #cbd5e1; text-align: left; width: 100px;">Ngày BH</th>
        <th style="padding: 8px; border: 1px solid #cbd5e1; text-align: center; width: 110px;">Thao tác</th>
      </tr>
    </thead>
    <tbody>{rows_html}</tbody>
  </table>
</div>
"""

    @classmethod
    def generate_van_ban_den_html(cls, vb: VanBanDen) -> str:
        """Sinh mã HTML xem trước chuẩn A4 cho Văn bản đến."""
        ngay_den_str = vb.ngay_den.strftime("ngày %d tháng %m năm %Y") if vb.ngay_den else "ngày ... tháng ... năm 2026"
        ngay_bh_str = vb.ngay_ban_hanh.strftime("ngày %d/%m/%Y") if vb.ngay_ban_hanh else "năm 2026"

        return f"""
<div class="vb-container">
  <table class="vb-header-table">
    <tr>
      <td style="width: 50%; text-align: center; vertical-align: top;">
        <div class="vb-agency-name">{vb.co_quan_ban_hanh.upper()}</div>
        <div class="vb-line-short"></div>
        <div class="vb-doc-number">Số: {vb.so_ky_hieu or '...'}</div>
      </td>
      <td style="width: 50%; text-align: center; vertical-align: top;">
        <div style="border: 2px solid #0284c7; border-radius: 8px; padding: 8px; background: #f0f9ff; display: inline-block; text-align: center;">
          <b style="color: #0369a1; font-size: 11pt;">SỞ GIÁO DỤC VÀ ĐÀO TẠO ĐÀ NẴNG</b><br>
          <span style="font-size: 13pt; font-weight: bold; color: #dc2626;">VĂN BẢN ĐẾN</span><br>
          <span style="font-size: 11pt;">Số đến: <b>{vb.so_den}</b></span><br>
          <span style="font-size: 10pt; font-style: italic;">{ngay_den_str}</span>
        </div>
      </td>
    </tr>
  </table>

  <div class="vb-title-block">
    <div class="vb-title-type">{vb.loai_van_ban.upper()}</div>
    <div class="vb-subject">{vb.trich_yeu}</div>
  </div>

  <div class="vb-content">
    <p><b>Cơ quan gửi:</b> {vb.co_quan_ban_hanh} | <b>Ngày ban hành:</b> {ngay_bh_str}</p>
    <p><b>Độ khẩn:</b> <span class="badge badge-danger">{vb.do_khan}</span> | <b>Độ mật:</b> {vb.do_mat}</p>
    <p><b>Nội dung trích yếu:</b> {vb.trich_yeu}</p>
    <div style="margin-top: 20px; padding: 14px; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px;">
      <b style="color: #0f172a;">Ý KIẾN CHỈ ĐẠO CỦA LÃNH ĐẠO SỞ:</b>
      <p style="margin: 6px 0; color: #1e3a8a; font-style: italic;">"{vb.noi_dung_chi_dao or 'Giao phòng chuyên môn chủ trì nghiên cứu, tham mưu xử lý đúng hạn.'}"</p>
      <div style="font-size: 11pt; color: #475569; margin-top: 8px;">
        • Cán bộ chỉ đạo: <b>{vb.nguoi_chi_dao.ho_va_ten if vb.nguoi_chi_dao else 'Lãnh đạo Sở'}</b><br>
        • Cán bộ chủ trì: <b>{vb.nguoi_chu_tri.ho_va_ten if vb.nguoi_chu_tri else 'Chuyên viên phụ trách'}</b><br>
        • Hạn xử lý: <b style="color: #dc2626;">{vb.han_xu_ly.strftime('%d/%m/%Y') if vb.han_xu_ly else 'Đúng hạn quy định'}</b>
      </div>
    </div>
  </div>
</div>
"""

    @staticmethod
    def _strip_accents(text: str) -> str:
        """Chuẩn hóa chuỗi tiếng Việt về dạng không dấu, chữ thường để so khớp linh hoạt."""
        raw = str(text or '').replace('đ', 'd').replace('Đ', 'D')
        decomposed = unicodedata.normalize('NFKD', raw)
        return ''.join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()

    @classmethod
    def _tokenize_query(cls, query: str) -> Tuple[str, List[str], bool]:
        """Tách từ khóa tìm kiếm, giữ mã hiệu số ký hiệu và nhận diện ngữ cảnh hồ sơ."""
        lower_q = (query or '').lower().strip()
        plain_q = cls._strip_accents(lower_q)
        raw_words = [w.strip('.,;:!?()"“”\'`') for w in lower_q.split()]
        raw_words = [w for w in raw_words if len(w) >= 2]

        conv_fillers_plain = {
            'toi', 'can', 'muon', 'xin', 'tim', 'xem', 'cho', 'cua', 'va', 'cac', 've',
            'trong', 'voi', 'giup', 'hay', 'nho', 'lay', 'du', 'lieu', 'khi', 'no', 'duoc',
            'da', 'vao', 'o', 'lai', 'nao', 'co', 'khong', 'tai', 'sao', 'ma', 'cung', 'nhung',
        }
        repo_nouns_plain = {
            'van', 'ban', 'ho', 'so', 'tai', 'lieu', 'kho', 'luu', 'tru',
            'tep', 'file', 'mau', 'bieu', 'cong', 'viec', 'di', 'den',
        }

        non_filler = [w for w in raw_words if cls._strip_accents(w) not in conv_fillers_plain]
        specific_plain = []
        for w in non_filler:
            w_plain = cls._strip_accents(w)
            if w_plain in repo_nouns_plain:
                continue
            if w_plain not in specific_plain:
                specific_plain.append(w_plain)
            for sub in re.findall(r'[a-z0-9]{2,}', w_plain):
                if sub not in repo_nouns_plain and sub not in specific_plain:
                    specific_plain.append(sub)

        if not specific_plain:
            specific_plain = [cls._strip_accents(w) for w in (non_filler or raw_words)]

        tokens_plain = [t for t in dict.fromkeys(specific_plain) if len(t) >= 2]
        dossier_hint = (
            bool(re.search(r'\bho\s+so\b', plain_q))
            or 'hs-' in plain_q
            or 'luu tru' in plain_q
        )
        return plain_q, tokens_plain, dossier_hint

    @classmethod
    def _score_entry(
        cls,
        phrase_plain: str,
        tokens_plain: List[str],
        code_str: str,
        title_str: str,
        meta_str: str = '',
        body_str: str = '',
    ) -> int:
        """Tính điểm khớp tổng hợp (không phân biệt dấu) cho một mục kho lưu trữ."""
        code_p = cls._strip_accents(code_str)
        title_p = cls._strip_accents(title_str)
        meta_p = cls._strip_accents(meta_str)
        body_p = cls._strip_accents(body_str)

        score = 0
        matched_any = False
        if phrase_plain:
            if phrase_plain == code_p or (len(phrase_plain) >= 3 and phrase_plain in code_p):
                score += 150
                matched_any = True
            elif len(phrase_plain) >= 3 and phrase_plain in title_p:
                score += 120
                matched_any = True
            elif len(phrase_plain) >= 3 and phrase_plain in meta_p:
                score += 80
                matched_any = True
            elif len(phrase_plain) >= 4 and phrase_plain in body_p:
                score += 45
                matched_any = True

        for tok in tokens_plain:
            if tok in code_p:
                score += 65
                matched_any = True
            elif tok in title_p:
                score += 35
                matched_any = True
            elif tok in meta_p:
                score += 25
                matched_any = True
            elif tok in body_p:
                score += 6
                matched_any = True

        return score if matched_any else 0

    @classmethod
    def search_repository(cls, query: str, limit: int = 4) -> List[Dict[str, Any]]:
        """
        Tìm kiếm tổng hợp trên toàn bộ kho lưu trữ:
        1. Văn bản đã ban hành trong Hồ sơ công việc / lưu trữ (VanBanBanHanh)
        2. Hồ sơ lưu trữ công việc (HoSoLuuTru)
        3. Kho văn bản đi (VanBanDi chưa lưu hoặc bổ sung)
        4. Kho văn bản đến (VanBanDen)
        5. Kho mẫu văn bản quy chuẩn (MauVanBan)
        """
        results: List[Dict[str, Any]] = []
        phrase_plain, tokens_plain, dossier_hint = cls._tokenize_query(query)
        archived_vb_di_ids = set()

        # 1. Tìm văn bản lưu trong Hồ sơ tài liệu (VanBanBanHanh)
        for doc in VanBanBanHanh.objects.select_related('ho_so').order_by('-ngay_ban_hanh', '-van_ban_id'):
            if doc.van_ban_di_id:
                archived_vb_di_ids.add(doc.van_ban_di_id)
            hs_code = doc.ho_so.ma_ho_so if doc.ho_so else ''
            hs_title = doc.ho_so.tieu_de if doc.ho_so else ''
            hs_dept = doc.ho_so.don_vi if doc.ho_so else ''
            meta_str = f"{doc.loai_van_ban} {doc.co_quan_ban_hanh} {doc.nguoi_ky} {hs_code} {hs_title} {hs_dept}"
            score = cls._score_entry(phrase_plain, tokens_plain, doc.so_ky_hieu, doc.trich_yeu, meta_str, doc.loai_van_ban)
            if score > 0:
                if dossier_hint and doc.ho_so_id:
                    score += 25
                media_url, _, is_pdf = ArchivalDocumentService.resolve_attachment(doc.tep_dinh_kem)
                hs_badge = f"Hồ sơ: {hs_code} ({hs_title})" if doc.ho_so else "Văn bản ban hành lưu trữ"
                results.append({
                    'score': score,
                    'mau_id': doc.van_ban_id,
                    'id': doc.van_ban_id,
                    'loai_tep': 'van_ban_ban_hanh',
                    'ma_mau': doc.so_ky_hieu,
                    'ten_mau': doc.trich_yeu,
                    'loai_van_ban': doc.loai_van_ban or 'Công văn',
                    'linh_vuc': hs_badge,
                    'tham_quyen_ky': doc.nguoi_ky or 'Lãnh đạo Sở',
                    'mo_ta': f"{hs_badge} | Ngày BH: {doc.ngay_ban_hanh.strftime('%d/%m/%Y') if doc.ngay_ban_hanh else ''}.",
                    'dinh_dang': 'PDF' if is_pdf else 'DOC',
                    'download_url': f"/api/ho-so/van-ban/{doc.van_ban_id}/tai-ve",
                    'media_url': media_url or '',
                })

        # 2. Tìm trực tiếp trong Kho Hồ sơ lưu trữ (HoSoLuuTru)
        for hs in HoSoLuuTru.objects.all().order_by('-ngay_tao'):
            meta_str = f"{hs.don_vi} {hs.nam_tai_lieu} {hs.thoi_han_bao_quan}"
            score = cls._score_entry(phrase_plain, tokens_plain, hs.ma_ho_so, hs.tieu_de, meta_str, hs.mo_ta or '')
            if score > 0:
                if dossier_hint:
                    score += 20
                doc_count = hs.van_ban.count()
                results.append({
                    'score': score,
                    'mau_id': hs.ho_so_id,
                    'id': hs.ho_so_id,
                    'loai_tep': 'ho_so',
                    'ma_mau': hs.ma_ho_so,
                    'ten_mau': f"Hồ sơ: {hs.tieu_de}",
                    'loai_van_ban': 'Hồ sơ lưu trữ',
                    'linh_vuc': hs.don_vi or 'Văn phòng Sở GD&ĐT',
                    'tham_quyen_ky': hs.nguoi_lap.ho_va_ten if hs.nguoi_lap else 'Văn thư',
                    'mo_ta': f"Hồ sơ năm {hs.nam_tai_lieu} | Lưu {doc_count} văn bản | Thời hạn: {hs.thoi_han_bao_quan}.",
                    'dinh_dang': 'HỒ SƠ',
                    'download_url': '',
                })

        # 3. Tìm trong Kho văn bản đi (VanBanDi chưa được liên kết trong VanBanBanHanh)
        for vb in VanBanDi.objects.all().order_by('-ngay_tao'):
            if vb.van_ban_id in archived_vb_di_ids:
                continue
            code_str = vb.so_ky_hieu or f"VB-DI-{vb.van_ban_id}"
            meta_str = f"{vb.loai_van_ban} {vb.don_vi_soan_thao} {vb.lanh_dao_ky_ten or ''}"
            score = cls._score_entry(phrase_plain, tokens_plain, code_str, vb.trich_yeu, meta_str, vb.noi_dung_tom_tat or '')
            if score > 0:
                results.append({
                    'score': score,
                    'mau_id': vb.van_ban_id,
                    'id': vb.van_ban_id,
                    'loai_tep': 'van_ban_di',
                    'ma_mau': vb.so_ky_hieu or f"VB-DI-{vb.van_ban_id}",
                    'ten_mau': vb.trich_yeu,
                    'loai_van_ban': vb.loai_van_ban,
                    'linh_vuc': vb.don_vi_soan_thao or 'Văn phòng Sở',
                    'tham_quyen_ky': vb.lanh_dao_ky_ten or 'Lãnh đạo Sở',
                    'mo_ta': f"Văn bản đi - Trạng thái: {vb.get_trang_thai_display()} | Người ký: {vb.lanh_dao_ky_ten or 'Lãnh đạo Sở'}.",
                    'dinh_dang': 'PDF',
                    'download_url': f"/api/van-ban-di/{vb.van_ban_id}/download",
                })

        # 4. Tìm trong Kho văn bản đến (VanBanDen)
        for vd in VanBanDen.objects.all().order_by('-van_ban_id'):
            code_str = f"{vd.so_den or ''} {vd.so_ky_hieu or ''}"
            meta_str = f"{vd.loai_van_ban} {vd.co_quan_ban_hanh or ''}"
            score = cls._score_entry(phrase_plain, tokens_plain, code_str, vd.trich_yeu, meta_str, vd.noi_dung_chi_dao or '')
            if score > 0:
                results.append({
                    'score': score,
                    'mau_id': vd.van_ban_id,
                    'id': vd.van_ban_id,
                    'loai_tep': 'van_ban_den',
                    'ma_mau': f"Số đến: {vd.so_den} ({vd.so_ky_hieu})",
                    'ten_mau': vd.trich_yeu,
                    'loai_van_ban': vd.loai_van_ban,
                    'linh_vuc': vd.co_quan_ban_hanh,
                    'tham_quyen_ky': vd.co_quan_ban_hanh,
                    'mo_ta': f"Văn bản đến từ {vd.co_quan_ban_hanh} | Hạn xử lý: {vd.han_xu_ly.strftime('%d/%m/%Y') if vd.han_xu_ly else 'Đúng hạn'}.",
                    'dinh_dang': 'PDF',
                    'download_url': f"/api/van-ban-den/{vd.van_ban_id}/download" if (vd.tep_dinh_kem_path or vd.tep_dinh_kem_ten) else '',
                })

        # 5. Tìm trong Kho mẫu văn bản (MauVanBan)
        for m in MauVanBan.objects.all():
            meta_str = f"{m.loai_van_ban} {m.linh_vuc}"
            score = cls._score_entry(phrase_plain, tokens_plain, m.ma_mau, m.ten_mau, meta_str, m.noi_dung_text or '')
            if score > 0:
                results.append({
                    'score': score,
                    'mau_id': m.mau_id,
                    'id': m.mau_id,
                    'loai_tep': 'mau_van_ban',
                    'ma_mau': m.ma_mau,
                    'ten_mau': m.ten_mau,
                    'loai_van_ban': m.loai_van_ban,
                    'linh_vuc': m.linh_vuc,
                    'tham_quyen_ky': 'Giám đốc Sở' if m.loai_van_ban in ('Quyết định', 'Kế hoạch') else ('Trưởng phòng' if m.loai_van_ban == 'Tờ trình' else 'Lãnh đạo Sở'),
                    'mo_ta': f"Biểu mẫu chuẩn {m.loai_van_ban.lower()} theo Nghị định 30/2020/NĐ-CP lĩnh vực {m.linh_vuc}.",
                    'dinh_dang': 'DOCX',
                    'download_url': f"/api/chatbot/mau-van-ban/{m.mau_id}/tai-ve",
                })

        # Sắp xếp kết quả theo điểm tương đồng cao nhất
        results.sort(key=lambda x: x.get('score', 0), reverse=True)

        # Fallback: Nếu không tìm thấy kết quả nào, trả về các mẫu văn bản phổ biến
        if not results:
            for m in MauVanBan.objects.all().order_by('-luot_xem')[:limit]:
                results.append({
                    'mau_id': m.mau_id,
                    'id': m.mau_id,
                    'loai_tep': 'mau_van_ban',
                    'ma_mau': m.ma_mau,
                    'ten_mau': m.ten_mau,
                    'loai_van_ban': m.loai_van_ban,
                    'linh_vuc': m.linh_vuc,
                    'tham_quyen_ky': 'Lãnh đạo Sở',
                    'mo_ta': f"Biểu mẫu chuẩn {m.loai_van_ban.lower()} theo Nghị định 30/2020/NĐ-CP lĩnh vực {m.linh_vuc}.",
                    'dinh_dang': 'DOCX',
                    'download_url': f"/api/chatbot/mau-van-ban/{m.mau_id}/tai-ve",
                })

        return results[:limit]

    @classmethod
    def process_message(
        cls,
        user_message: str,
        user: Optional[NguoiDung] = None
    ) -> Dict[str, Any]:
        """
        Xử lý tin nhắn người dùng, tra cứu kho lưu trữ và đề xuất danh sách file kèm bản xem trước.
        """
        clean_msg = sanitize_input_text(user_message).strip()
        intent = cls.classify_intent(clean_msg)
        suggested_templates = []
        next_suggestions = []
        answer = ""

        if intent == IntentType.CHAO_HOI:
            user_name = user.ho_va_ten if user else "Đồng chí"
            answer = (
                f"Kính chào {user_name}! Tôi là Trợ lý ảo tra cứu văn bản và biểu mẫu điều hành của Sở GD&ĐT TP. Đà Nẵng.\n"
                "Đồng chí chỉ cần **nhập từ khóa hoặc nội dung văn bản cần tìm** (ví dụ: *tờ trình kinh phí*, *quyết định khen thưởng*, "
                "*kế hoạch tuyển sinh*, *hướng dẫn năm học*...), tôi sẽ tự động kiểm tra kho lưu trữ, đề xuất danh sách file "
                "và hỗ trợ mở chế độ xem trước trực tiếp ngay trên màn hình."
            )
            next_suggestions = [
                "Mẫu tờ trình xin phê duyệt kinh phí hoạt động chuyên môn",
                "Mẫu quyết định khen thưởng giáo viên và học sinh giỏi",
                "Mẫu kế hoạch tổ chức kỳ thi tuyển sinh vào lớp 10",
                "Xem toàn bộ kho mẫu văn bản"
            ]

        elif intent == IntentType.HOI_THE_THUC:
            answer = (
                "Về quy chuẩn thể thức văn bản hành chính theo Nghị định 30/2020/NĐ-CP của Chính phủ:\n"
                "1. **Phông chữ**: Chuẩn Unicode Times New Roman, cỡ chữ 13 - 14.\n"
                "2. **Căn lề khổ A4**: Trên 20-25mm, Dưới 20-25mm, Trái 30-35mm, Phải 15-20mm.\n"
                "3. **Số ký hiệu**: Phải theo quy tắc Số/LoạiVB-TênViếtTắt (Ví dụ: 125/QĐ-SGDĐT).\n"
                "4. **Dấu và chữ ký số**: Đặt ngay ngắn tại vị trí thẩm quyền ký, không đè lên chữ."
            )
            suggested_templates = cls.search_repository(clean_msg, limit=2)
            next_suggestions = [
                "Mẫu công văn hướng dẫn triển khai nhiệm vụ năm học",
                "Mẫu thông báo nghỉ lễ và phân công trực cơ quan",
                "Quy trình luân chuyển văn bản đi"
            ]

        elif intent == IntentType.HOI_QUY_TRINH:
            answer = (
                "Quy trình luân chuyển văn bản đi tại Sở GD&ĐT gồm 4 bước chính:\n"
                "1. **Chuyên viên**: Soạn thảo dự thảo và gửi đính kèm tệp văn bản.\n"
                "2. **Văn thư Sở**: Tiếp nhận và kiểm tra thể thức văn bản, trả lại nếu chưa đạt chuẩn.\n"
                "3. **Lãnh đạo Sở**: Xem xét nội dung và thực hiện ký số điện tử phê duyệt.\n"
                "4. **Văn thư**: Cấp số chính thức từ sổ đăng ký, đóng dấu số và ban hành tới các đơn vị nhận."
            )
            suggested_templates = cls.search_repository(clean_msg, limit=2)
            next_suggestions = [
                "Mẫu tờ trình xin kinh phí",
                "Hướng dẫn chữ ký số SHA-256",
                "Xem toàn bộ kho mẫu văn bản"
            ]

        elif intent == IntentType.HOI_KY_SO:
            answer = (
                "Hệ thống tích hợp ký số xác thực chuẩn mật mã SHA-256 theo chứng thư số chuyên dùng Chính phủ. "
                "Lãnh đạo Sở có thể trực tiếp ký số trên giao diện 'Phê duyệt văn bản đi', hệ thống sẽ tự động ghim chứng thư "
                "và con dấu điện tử vào đúng tọa độ trang cuối tài liệu."
            )
            suggested_templates = cls.search_repository(clean_msg, limit=2)

        elif intent == IntentType.TIM_MAU:
            suggested_templates = cls.search_repository(clean_msg, limit=6)
            templates_str = ", ".join([f"'{m.get('ten_mau', '')}'" for m in suggested_templates])
            answer = (
                f"Dưới đây là các văn bản/mẫu biểu phù hợp nhất với yêu cầu của đồng chí trong kho lưu trữ & hồ sơ công việc của Sở: "
                f"{templates_str}. Đồng chí có thể nhấn xem chi tiết hoặc tải xuống để sử dụng ngay."
            )
            next_suggestions = [
                "Mẫu quyết định khen thưởng giáo viên và học sinh giỏi",
                "Mẫu kế hoạch tổ chức kỳ thi tuyển sinh vào lớp 10",
                "Xem toàn bộ kho mẫu văn bản"
            ]

        else:
            # Tra cứu kho lưu trữ & hồ sơ công việc theo nội dung văn bản người dùng nhập
            suggested_templates = cls.search_repository(clean_msg, limit=6)
            count = len(suggested_templates)
            answer = (
                f"Tôi đã kiểm tra kho mẫu văn bản, văn bản đi/đến và kho **Hồ sơ tài liệu công việc** của Sở GD&ĐT, "
                f"tìm thấy **{count} tài liệu/hồ sơ** phù hợp nhất với yêu cầu của đồng chí. "
                f"Đồng chí có thể nhấn nút **'Xem trước (Preview)'** hoặc **'Tải tệp về'** ngay bên dưới."
            )
            next_suggestions = [
                "Mẫu quyết định khen thưởng giáo viên và học sinh giỏi",
                "Mẫu kế hoạch tổ chức kỳ thi tuyển sinh vào lớp 10",
                "Xem toàn bộ kho mẫu văn bản"
            ]

        # Lưu lịch sử hội thoại
        template_ids = ",".join([str(t.get('mau_id', '')) for t in suggested_templates]) if suggested_templates else ""
        compact_cards = [
            {
                'mau_id': t.get('mau_id') or t.get('id'),
                'id': t.get('id') or t.get('mau_id'),
                'ma_mau': t.get('ma_mau', ''),
                'ten_mau': t.get('ten_mau', ''),
                'loai_van_ban': t.get('loai_van_ban', ''),
                'linh_vuc': t.get('linh_vuc', ''),
                'tham_quyen_ky': t.get('tham_quyen_ky', ''),
                'mo_ta': t.get('mo_ta', ''),
                'loai_tep': t.get('loai_tep', 'mau'),
                'download_url': t.get('download_url', ''),
            }
            for t in suggested_templates
        ]
        chat_record = None
        try:
            chat_record = LichSuChat.objects.create(
                nguoi_dung=user,
                cau_hoi=clean_msg,
                cau_tra_loi=answer,
                mau_de_xuat_ids=template_ids,
                mau_de_xuat_json=json.dumps(compact_cards, ensure_ascii=False) if compact_cards else '',
            )
        except Exception:
            pass

        return {
            'tin_nhan_id': chat_record.tin_nhan_id if chat_record else None,
            'thoi_gian': format_local_datetime(chat_record.thoi_gian, '%H:%M %d/%m/%Y') if chat_record else '',
            'answer': answer,
            'intent': intent,
            'suggested_templates': suggested_templates,
            'next_suggestions': next_suggestions
        }
