function openPreviewModal(docId, fileType, fileName, trichYeu, soKyHieu) {
      const modal = document.getElementById('previewModal');
      const modalTitle = document.getElementById('previewModalTitle');
      const modalSubtitle = document.getElementById('previewModalSubtitle');
      const downloadBtn = document.getElementById('previewDownloadBtn');
      const iframe = document.getElementById('previewIframe');
      const loading = document.getElementById('previewLoading');

      if (modalTitle) modalTitle.textContent = (soKyHieu ? `[${soKyHieu}] ` : '') + (fileName || 'Xem trước văn bản');
      if (modalSubtitle) modalSubtitle.textContent = trichYeu || '';
      if (downloadBtn) {
        downloadBtn.href = `/api/van-ban-di/${docId}/download?type=${fileType || 'goc'}`;
        downloadBtn.download = fileName || 'van_ban';
      }

      if (loading) loading.style.display = 'none';
      if (iframe) {
        iframe.src = `/api/van-ban-di/${docId}/preview?type=${encodeURIComponent(fileType || 'goc')}&_t=${Date.now()}`;
      }

      if (modal) modal.style.display = 'flex';
      document.body.style.overflow = 'hidden';
    }

    function onPreviewLoaded() {
      const loading = document.getElementById('previewLoading');
      if (loading) loading.style.display = 'none';
    }

    function closePreviewModal() {
      const modal = document.getElementById('previewModal');
      const iframe = document.getElementById('previewIframe');
      const loading = document.getElementById('previewLoading');
      if (modal) modal.style.display = 'none';
      if (iframe) iframe.src = '';
      if (loading) loading.style.display = 'none';
      document.body.style.overflow = '';
    }

    function printPreviewFrame() {
      const iframe = document.getElementById('previewIframe');
      if (iframe && iframe.contentWindow) {
        iframe.contentWindow.focus();
        iframe.contentWindow.print();
      }
    }

    window.openPreviewModal = openPreviewModal;
    window.closePreviewModal = closePreviewModal;
    window.onPreviewLoaded = onPreviewLoaded;
    window.printPreviewFrame = printPreviewFrame;

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closePreviewModal();
    });

    document.addEventListener('DOMContentLoaded', async () => {
      const user = await window.AuthGuard.check();
      if (!user) return;

      const urlParams = new URLSearchParams(window.location.search);
      const docId = urlParams.get('id');
      if (!docId) {
        window.location.replace('danh-sach.html');
        return;
      }

      const STATUS_LABELS = {
        'CHO_VAN_THU_KIEM_TRA': '<span class="badge badge-warning">Chờ Văn thư kiểm tra</span>',
        'VAN_THU_TRA_LAI': '<span class="badge badge-danger">Văn thư trả lại</span>',
        'CHO_LANH_DAO_KY': '<span class="badge badge-primary">Chờ Lãnh đạo ký</span>',
        'CHO_LANH_DAO_DUYET': '<span class="badge badge-primary">Chờ Lãnh đạo ký</span>',
        'LANH_DAO_TRA_LAI': '<span class="badge badge-danger">Lãnh đạo trả lại</span>',
        'DA_KY_CHO_BAN_HANH': '<span class="badge badge-info">Đã ký (Chờ ban hành)</span>',
        'DA_DUYET': '<span class="badge badge-info">Đã ký (Chờ ban hành)</span>',
        'DA_BAN_HANH': '<span class="badge badge-success">Đã ban hành chính thức</span>',
        'YEU_CAU_CHINH_SUA': '<span class="badge badge-danger">Yêu cầu sửa đổi</span>'
      };

      async function loadDetail() {
        try {
          const doc = await window.vanBanDiService.getById(docId);
          document.getElementById('docTitle').textContent = `Văn bản: ${doc.so_ky_hieu}`;
          document.getElementById('docSubTitle').textContent = `Mã văn bản #${doc.id} | Ngày tạo: ${doc.ngay_tao || doc.ngay_soan}`;
          document.getElementById('docTrichYeu').textContent = doc.trich_yeu;
          document.getElementById('docDonVi').textContent = doc.don_vi_soan_thao;
          document.getElementById('docNguoiSoan').textContent = `${doc.nguoi_soan_thao} ${doc.nguoi_soan_email ? `(${doc.nguoi_soan_email})` : ''}`;
          document.getElementById('docLanhDao').textContent = doc.lanh_dao_ky || 'Lãnh đạo Sở';
          document.getElementById('docLoai').textContent = doc.loai_van_ban;
          document.getElementById('docDoKhan').textContent = doc.do_khan || 'Bình thường';
          document.getElementById('docNgaySoan').textContent = doc.ngay_soan || doc.ngay_tao || '';
          document.getElementById('docNgayBanHanh').textContent = doc.ngay_ban_hanh || 'Chưa ban hành chính thức';
          document.getElementById('docVanThu').textContent = doc.van_thu_ten || 'Văn phòng Sở';
          document.getElementById('docNoiNhan').textContent = doc.noi_nhan || 'Các cơ quan liên quan';
          document.getElementById('docStatusBadge').innerHTML = STATUS_LABELS[doc.trang_thai] || doc.trang_thai;

          if (doc.ly_do_chinh_sua) {
            document.getElementById('docLyDoChinhSua').textContent = doc.ly_do_chinh_sua;
            document.getElementById('correctionBox').style.display = 'block';
          } else {
            document.getElementById('correctionBox').style.display = 'none';
          }

          // Hiển thị danh sách tệp đính kèm
          const attachContainer = document.getElementById('attachmentsList');
          if (doc.tep_dinh_kem && doc.tep_dinh_kem.length) {
            attachContainer.innerHTML = doc.tep_dinh_kem.map(f => `
              <div style="display: flex; align-items: center; justify-content: space-between; padding: 12px; background-color: #f1f5f9; border-radius: 6px; flex-wrap: wrap; gap: 8px;">
                <div>
                  <b style="font-size: 13.5px;">${f.ten_tep}</b>
                  <div style="font-size: 11.5px; color: #64748b;">${f.dung_luong} | ${f.loai === 'da_ky' ? '<b style="color: #10b981;">Bản có chữ ký số</b>' : 'Bản dự thảo'}</div>
                </div>
                <div class="d-flex gap-2">
                  <button type="button" class="btn btn-primary btn-sm" onclick="openPreviewModal(${docId}, '${f.loai}', '${f.ten_tep.replace(/'/g, "\\'")}', '${(doc.trich_yeu || '').replace(/'/g, "\\'")}', '${doc.so_ky_hieu || ''}')" title="Xem trước tài liệu trực tiếp">
                    Xem trước
                  </button>
                  <a href="${f.download_url || `/api/van-ban-di/${docId}/download?type=${f.loai}`}" target="_blank" class="btn btn-outline-secondary btn-sm" download="${f.ten_tep}" title="Tải tệp về máy tính">
                    Tải về
                  </a>
                </div>
              </div>
            `).join('');
          }

          // Hiển thị lịch sử
          const histContainer = document.getElementById('historyTimeline');
          if (doc.lich_su && doc.lich_su.length) {
            histContainer.innerHTML = doc.lich_su.map(h => `
              <div style="border-left: 2px solid #0284c7; padding-left: 10px; margin-bottom: 6px;">
                <div><b>${h.thoi_gian}</b> - <span class="badge badge-info">${h.hanh_dong}</span></div>
                <div style="color: #334155;">${h.noi_dung || 'Thực hiện tác vụ'}</div>
              </div>
            `).join('');
          } else {
            histContainer.innerHTML = '<span class="text-muted">Chưa có lịch sử xử lý.</span>';
          }

          // Thiết lập Action Control Panel
          setupActionPanel(user, doc);

        } catch (err) {
          window.Toast.error(err.message);
        }
      }

      function setupActionPanel(user, doc) {
        const panel = document.getElementById('actionControlPanel');
        const promptText = document.getElementById('actionPromptText');
        const buttonsContainer = document.getElementById('actionButtonsContainer');
        panel.style.display = 'none';
        buttonsContainer.innerHTML = '';

        if (user.vai_tro === 'VAN_THU' && doc.trang_thai === 'CHO_VAN_THU_KIEM_TRA') {
          panel.style.display = 'block';
          promptText.textContent = 'Dự thảo mới do Chuyên viên trình. Văn thư kiểm tra thể thức và quyết định xử lý:';
          buttonsContainer.innerHTML = `
            <button class="btn btn-success btn-sm" id="btnForwardLeader">
              Trình Lãnh đạo ký
            </button>
            <button class="btn btn-danger btn-sm" id="btnRejectClerk">
              Trả lại Chuyên viên
            </button>
          `;

          document.getElementById('btnForwardLeader').onclick = async () => {
            const note = prompt('Nhập ý kiến / ghi chú trình Lãnh đạo ký:', 'Văn thư đã kiểm tra thể thức đạt yêu cầu.');
            if (note !== null) {
              await window.api.post(`/api/van-ban-di/${doc.id}/trinh-lanh-dao`, { ghi_chu: note });
              window.Toast.success('Đã chuyển trình Lãnh đạo ký số thành công!');
              if (window.NotificationBell && typeof window.NotificationBell.update === 'function') {
                try { await window.NotificationBell.update(); } catch (_) {}
              }
              loadDetail();
            }
          };

          document.getElementById('btnRejectClerk').onclick = async () => {
            const reason = prompt('Nhập lý do hoàn trả cho Chuyên viên làm lại:');
            if (reason && reason.trim()) {
              await window.api.post(`/api/van-ban-di/${doc.id}/van-thu-tra-lai`, { ly_do: reason.trim() });
              window.Toast.info('Đã trả lại văn bản cho Chuyên viên!');
              if (window.NotificationBell && typeof window.NotificationBell.update === 'function') {
                try { await window.NotificationBell.update(); } catch (_) {}
              }
              loadDetail();
            }
          };

        } else if (user.vai_tro === 'LANH_DAO' && (doc.trang_thai === 'CHO_LANH_DAO_KY' || doc.trang_thai === 'CHO_LANH_DAO_DUYET')) {
          panel.style.display = 'block';
          promptText.textContent = 'Dự thảo đã được Văn thư kiểm tra. Lãnh đạo xem xét ký số điện tử hoặc hoàn trả:';
          buttonsContainer.innerHTML = `
            <button class="btn btn-success btn-sm" id="btnSignDoc">
              Ký số điện tử & Phê duyệt
            </button>
            <button class="btn btn-danger btn-sm" id="btnLeaderReject">
              Yêu cầu chỉnh sửa
            </button>
          `;

          document.getElementById('btnSignDoc').onclick = async () => {
            if (confirm('Đồng chí đồng ý gán chữ ký số điện tử phê duyệt văn bản này?')) {
              await window.api.post(`/api/van-ban-di/${doc.id}/ky-so`, {
                y_kien: 'Đồng ý ban hành.',
                is_percentage: true,
                page: 1,
                x: 60.0,
                y: 75.0
              });
              window.Toast.success('Đã ký số điện tử thành công! Chuyển văn bản về Văn thư để cấp số ban hành.');
              if (window.NotificationBell && typeof window.NotificationBell.update === 'function') {
                try { await window.NotificationBell.update(); } catch (_) {}
              }
              loadDetail();
            }
          };

          document.getElementById('btnLeaderReject').onclick = async () => {
            const reason = prompt('Nhập ý kiến chỉ đạo yêu cầu chỉnh sửa:');
            if (reason && reason.trim()) {
              await window.api.post(`/api/van-ban-di/${doc.id}/tu-choi`, { ly_do: reason.trim() });
              window.Toast.info('Đã hoàn trả yêu cầu chỉnh sửa!');
              if (window.NotificationBell && typeof window.NotificationBell.update === 'function') {
                try { await window.NotificationBell.update(); } catch (_) {}
              }
              loadDetail();
            }
          };

        } else if (user.vai_tro === 'VAN_THU' && (doc.trang_thai === 'DA_KY_CHO_BAN_HANH' || doc.trang_thai === 'DA_DUYET')) {
          panel.style.display = 'block';
          promptText.textContent = 'Lãnh đạo đã ký số điện tử hoàn tất. Văn thư vào sổ lấy số và phát hành chính thức:';
          buttonsContainer.innerHTML = `
            <button class="btn btn-success btn-sm" id="btnPublishDoc">
              Cấp số hiệu & Ban hành chính thức
            </button>
          `;

          document.getElementById('btnPublishDoc').onclick = async () => {
            const type = doc.loai_van_ban || '';
            const suffix = type === 'Kế hoạch' ? 'KH' : (type === 'Quyết định' ? 'QĐ' : 'VP');
            let defaultSo = doc.so_ky_hieu || `1356/SGDĐT-${suffix}`;
            if (!doc.so_ky_hieu) {
              try {
                const numRes = await window.api.get('/api/van-ban-di/next-number', { loai: type });
                if (numRes && numRes.so_ky_hieu) defaultSo = numRes.so_ky_hieu;
              } catch (_) {}
            }
            const num = prompt('Nhập số ký hiệu chính thức vào sổ văn bản đi:', defaultSo);
            if (num && num.trim()) {
              const pubRes = await window.api.post(`/api/van-ban-di/${doc.id}/ban-hanh`, {
                so_ky_hieu: num.trim(),
                ngay_ban_hanh: new Date().toISOString().split('T')[0]
              });
              const hsNote = pubRes && pubRes.ho_so ? ` (đã lưu vào hồ sơ ${pubRes.ho_so.ma_ho_so})` : '';
              window.Toast.success(`Đã ban hành văn bản chính thức số ${num.trim()}${hsNote}!`);
              if (window.NotificationBell && typeof window.NotificationBell.update === 'function') {
                try { await window.NotificationBell.update(); } catch (_) {}
              }
              loadDetail();
            }
          };

        } else if ((user.vai_tro === 'CHUYEN_VIEN' || (doc.nguoi_soan_id && doc.nguoi_soan_id === user.id)) && (doc.trang_thai === 'VAN_THU_TRA_LAI' || doc.trang_thai === 'LANH_DAO_TRA_LAI')) {
          panel.style.display = 'block';
          promptText.textContent = doc.trang_thai === 'VAN_THU_TRA_LAI'
            ? 'Văn thư đã trả lại dự thảo yêu cầu chỉnh sửa. Chuyên viên cập nhật và gửi lại:'
            : 'Lãnh đạo Sở đã trả lại dự thảo yêu cầu chỉnh sửa. Chuyên viên cập nhật và gửi lại:';
          buttonsContainer.innerHTML = `
            <a href="soan-thao.html?id=${doc.id}" class="btn btn-danger btn-sm">
              Sửa & gửi lại văn bản
            </a>
          `;

        } else if (doc.trang_thai === 'DA_BAN_HANH') {
          panel.style.display = 'block';
          promptText.innerHTML = `<span style="color: #10b981;">Văn bản đã được ban hành chính thức. Tất cả cán bộ có thể tải tệp có chữ ký số điện tử bên dưới.</span>`;
          if (doc.co_file_da_ky) {
            buttonsContainer.innerHTML = `
              <a href="/api/van-ban-di/${doc.id}/download?type=da_ky" target="_blank" class="btn btn-success btn-sm">
                Tải văn bản đã ký số (PDF)
              </a>
            `;
          }
        }
      }

      loadDetail();
    });
