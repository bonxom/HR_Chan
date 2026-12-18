/** Câu đồng ý lưu hồ sơ, dùng chung cho form nộp và bước đồng ý lại khi thời hạn đổi. */
export function RetentionConsentText({ months }: { months: number }) {
  return (
    <span className="leading-relaxed">
      Tôi đồng ý cho công ty thu thập, xử lý dữ liệu cá nhân trong hồ sơ để phục vụ tuyển dụng và lưu hồ sơ
      trong {months} tháng vào kho ứng viên tiềm năng theo Nghị định 13/2023/NĐ-CP.
    </span>
  );
}
