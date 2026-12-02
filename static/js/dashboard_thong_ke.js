document.addEventListener('DOMContentLoaded', async () => {
  const user = await window.AuthGuard.check();
  if (!user) return;

  const periodSelect = document.getElementById('periodSelect');
  const periodBadge = document.getElementById('periodBadge');
  const docTypesBadge = document.getElementById('docTypesBadge');
  const kpiCards = Array.from(document.querySelectorAll('.stat-card[data-kpi-type]'));

  const modalEl = document.getElementById('drilldownModal');
  const modalTitleEl = document.getElementById('drilldownTitle');
  const modalSubtitleEl = document.getElementById('drilldownSubtitle');
  const modalBodyEl = document.getElementById('drilldownBody');
  const modalOpenBtn = document.getElementById('drilldownOpenPageBtn');
  const closeBtn1 = document.getElementById('closeDrilldownBtn');
  const closeBtn2 = document.getElementById('closeDrilldownBtn2');

  let currentPeriod = periodSelect ? periodSelect.value : '2026';
  let chartLuuLuong = null;
  let chartCongViec = null;
  let chartLoaiVB = null;
  let chartPhongBan = null;

  const escapeHtml = (val) => String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');

  function closeModal() {
    if (modalEl) modalEl.style.display = 'none';
  }
  if (closeBtn1) closeBtn1.addEventListener('click', closeModal);
  if (closeBtn2) closeBtn2.addEventListener('click', closeModal);
  if (modalEl) {
    modalEl.addEventListener('click', (e) => {
      if (e.target === modalEl) closeModal();
    });
  }

  async function openDrilldown(type, value = '', fallbackTitle = 'Chi tiết thống kê') {
    if (!modalEl || !modalBodyEl) return;
    modalTitleEl.textContent = fallbackTitle;
    modalSubtitleEl.textContent = 'Đang nạp danh sách chi tiết từ máy chủ...';
    modalBodyEl.innerHTML = '<tr><td colspan="6" class="text-center p-4 text-muted">Đang tải dữ liệu...</td></tr>';
    modalEl.style.display = 'flex';

    try {
      const res = await window.thongKeService.getDetails(currentPeriod, type, value);
      if (!res || !res.thanh_cong) {
        modalBodyEl.innerHTML = '<tr><td colspan="6" class="text-center p-4 text-danger">Không thể tải dữ liệu chi tiết.</td></tr>';
        return;
      }

      modalTitleEl.textContent = res.title || fallbackTitle;
      modalSubtitleEl.textContent = `Tìm thấy ${res.tong_so || 0} bản ghi phù hợp`;
      if (modalOpenBtn && res.target_url) {
        modalOpenBtn.href = res.target_url;
      }

      const items = res.du_lieu || [];
      if (items.length === 0) {
        modalBodyEl.innerHTML = '<tr><td colspan="6" class="text-center p-4 text-muted">Không có bản ghi nào trong mục này cho kỳ đã chọn.</td></tr>';
        return;
      }

      modalBodyEl.innerHTML = items.map((item) => `
        <tr>
          <td><span class="badge" style="background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; font-size: 11px;">${escapeHtml(item.loai_muc)}</span></td>
          <td style="font-family: Consolas, monospace; font-size: 12px; font-weight: 600; color: #0284c7; white-space: nowrap;">${escapeHtml(item.ma)}</td>
          <td style="max-width: 260px;">
            <a href="${escapeHtml(item.url || '#')}" style="color: #0f172a; font-weight: 600; text-decoration: none;">${escapeHtml(item.tieu_de)}</a>
          </td>
          <td style="font-size: 12px; color: #475569;">${escapeHtml(item.don_vi)}</td>
          <td style="font-size: 12px; color: #334155;">${escapeHtml(item.trang_thai)}</td>
          <td style="font-size: 12px; color: #64748b; white-space: nowrap;">${escapeHtml(item.ngay || '---')}</td>
        </tr>
      `).join('');
    } catch (err) {
      modalBodyEl.innerHTML = `<tr><td colspan="6" class="text-center p-4 text-danger">Lỗi tải chi tiết: ${escapeHtml(err.message)}</td></tr>`;
    }
  }

  kpiCards.forEach((card) => {
    const triggerCard = () => {
      kpiCards.forEach((c) => c.classList.remove('is-active'));
      card.classList.add('is-active');
      const kpiType = card.dataset.kpiType || 'tong_vb';
      const labelEl = card.querySelector('.stat-label');
      openDrilldown(kpiType, '', labelEl ? labelEl.textContent.trim() : 'Chi tiết');
    };
    card.addEventListener('click', triggerCard);
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        triggerCard();
      }
    });
  });

  function setPointerOnHover(event, elements) {
    if (event && event.native && event.native.target) {
      event.native.target.style.cursor = elements && elements.length > 0 ? 'pointer' : 'default';
    }
  }

  async function renderStatistics(period) {
    currentPeriod = period || '2026';
    const data = await window.thongKeService.getOverview(currentPeriod);
    if (!data) return;

    if (data.summary) {
      const elTong = document.getElementById('kpiTongVB');
      const elDen = document.getElementById('kpiVbDen');
      const elDi = document.getElementById('kpiVbDi');
      const elRate = document.getElementById('kpiTyLeDungHan');
      if (elTong) elTong.innerText = Number(data.summary.tong_van_ban || 0).toLocaleString();
      if (elDen) elDen.innerText = Number(data.summary.vb_den || 0).toLocaleString();
      if (elDi) elDi.innerText = Number(data.summary.vb_di || 0).toLocaleString();
      if (elRate) elRate.innerText = `${data.summary.ty_le_dung_han ?? 100}%`;
    }

    if (periodBadge && data.period_label) {
      periodBadge.textContent = data.period_label;
    }
    if (docTypesBadge && data.co_cau_loai_van_ban?.labels) {
      docTypesBadge.textContent = `${data.co_cau_loai_van_ban.labels.length} thể loại`;
    }

    if (typeof Chart === 'undefined') {
      console.warn('Thư viện Chart.js chưa sẵn sàng.');
      return;
    }

    Chart.defaults.font.family = "system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif";
    Chart.defaults.color = '#64748b';

    if (chartLuuLuong) chartLuuLuong.destroy();
    if (chartCongViec) chartCongViec.destroy();
    if (chartLoaiVB) chartLoaiVB.destroy();
    if (chartPhongBan) chartPhongBan.destroy();

    const monthsList = data.van_ban_theo_thang?.months || [];

    // 1. Biểu đồ lưu lượng tháng
    chartLuuLuong = new Chart(document.getElementById('chartLuuLuong'), {
      type: 'bar',
      data: {
        labels: data.van_ban_theo_thang.labels,
        datasets: [
          {
            label: 'Văn bản đến',
            data: data.van_ban_theo_thang.vb_den,
            backgroundColor: '#0284c7',
            borderRadius: 6,
            barPercentage: 0.65,
            categoryPercentage: 0.75
          },
          {
            label: 'Văn bản đi',
            data: data.van_ban_theo_thang.vb_di,
            backgroundColor: '#10b981',
            borderRadius: 6,
            barPercentage: 0.65,
            categoryPercentage: 0.75
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        onHover: setPointerOnHover,
        onClick: (evt, elements) => {
          if (!elements || elements.length === 0) return;
          const idx = elements[0].index;
          const monthNum = monthsList[idx] || String(data.van_ban_theo_thang.labels[idx] || '').replace(/\D+/g, '');
          if (monthNum) {
            openDrilldown('thang', String(monthNum), `Văn bản trong ${data.van_ban_theo_thang.labels[idx]}`);
          }
        },
        plugins: {
          legend: {
            position: 'top',
            align: 'end',
            labels: {
              usePointStyle: true,
              pointStyle: 'circle',
              boxWidth: 8,
              boxHeight: 8,
              padding: 16,
              font: { size: 12, weight: '500' }
            }
          },
          tooltip: {
            backgroundColor: '#1e293b',
            titleFont: { size: 12.5, weight: '600' },
            bodyFont: { size: 12 },
            padding: 10,
            cornerRadius: 8
          }
        },
        scales: {
          x: { grid: { display: false }, ticks: { font: { size: 11.5 } } },
          y: { beginAtZero: true, grid: { color: '#f1f5f9', drawBorder: false }, ticks: { font: { size: 11 }, precision: 0 } }
        }
      }
    });

    // 2. Biểu đồ Doughnut công việc
    const pctValue = data.tinh_hinh_xu_ly_cong_viec.percent || '100%';
    const statusKeys = data.tinh_hinh_xu_ly_cong_viec.status_keys || ['HOAN_THANH', 'DANG_THUC_HIEN', 'QUA_HAN'];
    chartCongViec = new Chart(document.getElementById('chartCongViec'), {
      type: 'doughnut',
      data: {
        labels: data.tinh_hinh_xu_ly_cong_viec.labels,
        datasets: [{
          data: data.tinh_hinh_xu_ly_cong_viec.data,
          backgroundColor: ['#10b981', '#0284c7', '#f43f5e'],
          borderWidth: 3,
          borderColor: '#ffffff',
          borderRadius: 6,
          hoverOffset: 6
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '72%',
        onHover: setPointerOnHover,
        onClick: (evt, elements) => {
          if (!elements || elements.length === 0) return;
          const idx = elements[0].index;
          const key = statusKeys[idx] || 'DANG_THUC_HIEN';
          const lbl = data.tinh_hinh_xu_ly_cong_viec.labels[idx] || 'Công việc';
          openDrilldown('trang_thai_cv', key, lbl);
        },
        plugins: {
          legend: {
            position: 'bottom',
            labels: {
              usePointStyle: true,
              pointStyle: 'circle',
              boxWidth: 8,
              boxHeight: 8,
              padding: 14,
              font: { size: 11.5, weight: '500' }
            }
          },
          tooltip: {
            backgroundColor: '#1e293b',
            titleFont: { size: 12.5, weight: '600' },
            bodyFont: { size: 12 },
            padding: 10,
            cornerRadius: 8
          }
        }
      },
      plugins: [{
        id: 'centerTextTask',
        beforeDraw(chart) {
          const { width, height, ctx } = chart;
          const area = chart.chartArea;
          if (!area) return;
          const cx = (area.left + area.right) / 2;
          const cy = (area.top + area.bottom) / 2;
          ctx.restore();
          ctx.font = '700 22px system-ui, -apple-system, sans-serif';
          ctx.textBaseline = 'middle';
          ctx.fillStyle = '#0f172a';
          const text = String(pctValue);
          ctx.fillText(text, Math.round(cx - ctx.measureText(text).width / 2), cy - 10);

          ctx.font = '600 10.5px system-ui, -apple-system, sans-serif';
          ctx.fillStyle = '#64748b';
          const subText = 'ĐÚNG HẠN';
          ctx.fillText(subText, Math.round(cx - ctx.measureText(subText).width / 2), cy + 14);
          ctx.save();
        }
      }]
    });

    // 3. Biểu đồ Doughnut phân bổ loại văn bản
    const typeCounts = data.co_cau_loai_van_ban?.counts || [];
    chartLoaiVB = new Chart(document.getElementById('chartLoaiVB'), {
      type: 'doughnut',
      data: {
        labels: data.co_cau_loai_van_ban.labels,
        datasets: [{
          data: data.co_cau_loai_van_ban.data,
          backgroundColor: ['#0284c7', '#6366f1', '#10b981', '#f59e0b', '#8b5cf6', '#06b6d4', '#ec4899'],
          borderWidth: 2,
          borderColor: '#ffffff',
          borderRadius: 4,
          hoverOffset: 5
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '62%',
        onHover: setPointerOnHover,
        onClick: (evt, elements) => {
          if (!elements || elements.length === 0) return;
          const idx = elements[0].index;
          const docType = data.co_cau_loai_van_ban.labels[idx];
          if (docType) {
            openDrilldown('loai_van_ban', docType, `Văn bản thể loại: ${docType}`);
          }
        },
        plugins: {
          legend: {
            position: 'right',
            labels: {
              usePointStyle: true,
              pointStyle: 'circle',
              boxWidth: 8,
              boxHeight: 8,
              padding: 12,
              font: { size: 11.5, weight: '500' }
            }
          },
          tooltip: {
            backgroundColor: '#1e293b',
            titleFont: { size: 12.5, weight: '600' },
            bodyFont: { size: 12 },
            padding: 10,
            cornerRadius: 8,
            callbacks: {
              label: function (ctx) {
                const cnt = typeCounts[ctx.dataIndex];
                return cnt !== undefined ? ` ${ctx.label}: ${cnt} VB (${ctx.raw}%)` : ` ${ctx.label}: ${ctx.raw}%`;
              }
            }
          }
        }
      },
      plugins: [{
        id: 'centerTextDocTypes',
        beforeDraw(chart) {
          const chartArea = chart.chartArea;
          if (!chartArea) return;
          const centerX = (chartArea.left + chartArea.right) / 2;
          const centerY = (chartArea.top + chartArea.bottom) / 2;
          const { ctx } = chart;
          ctx.restore();
          ctx.font = '700 18px system-ui, -apple-system, sans-serif';
          ctx.textBaseline = 'middle';
          ctx.fillStyle = '#0f172a';
          const text = '100%';
          ctx.fillText(text, Math.round(centerX - ctx.measureText(text).width / 2), centerY - 8);

          ctx.font = '600 10px system-ui, -apple-system, sans-serif';
          ctx.fillStyle = '#64748b';
          const subText = 'CƠ CẤU';
          ctx.fillText(subText, Math.round(centerX - ctx.measureText(subText).width / 2), centerY + 12);
          ctx.save();
        }
      }]
    });

    // 4. Biểu đồ ngang phòng ban
    chartPhongBan = new Chart(document.getElementById('chartPhongBan'), {
      type: 'bar',
      data: {
        labels: data.van_ban_theo_phong_ban.labels,
        datasets: [{
          label: 'Số văn bản & công việc phụ trách',
          data: data.van_ban_theo_phong_ban.data,
          backgroundColor: '#3b82f6',
          hoverBackgroundColor: '#2563eb',
          borderRadius: 6,
          barPercentage: 0.65,
          categoryPercentage: 0.8
        }]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        onHover: setPointerOnHover,
        onClick: (evt, elements) => {
          if (!elements || elements.length === 0) return;
          const idx = elements[0].index;
          const deptLabel = data.van_ban_theo_phong_ban.labels[idx];
          if (deptLabel) {
            openDrilldown('phong_ban', deptLabel, `Hồ sơ & công việc: ${deptLabel}`);
          }
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: '#1e293b',
            titleFont: { size: 12.5, weight: '600' },
            bodyFont: { size: 12 },
            padding: 10,
            cornerRadius: 8
          }
        },
        scales: {
          x: { beginAtZero: true, grid: { color: '#f1f5f9', drawBorder: false }, ticks: { font: { size: 11 }, precision: 0 } },
          y: { grid: { display: false }, ticks: { font: { size: 12, weight: '500' }, color: '#334155' } }
        }
      }
    });
  }

  if (periodSelect) {
    periodSelect.addEventListener('change', () => {
      renderStatistics(periodSelect.value);
    });
  }

  await renderStatistics(currentPeriod);
});
