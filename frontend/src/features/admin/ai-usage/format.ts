export function formatUsd(value: string): string {
  if (!/^-?\d+(\.\d+)?$/.test(value)) return '—';
  const negative = value.startsWith('-');
  const [whole, decimal = ''] = (negative ? value.slice(1) : value).split('.');
  const fraction = decimal.replace(/0+$/, '').padEnd(2, '0');
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return `${negative ? '-' : ''}$${grouped}.${fraction}`;
}
export function validDecimal(value: string, places: number): boolean {
  if (!new RegExp(`^\\d+(\\.\\d{1,${places}})?$`).test(value)) return false;
  const [whole, fraction = ''] = value.split('.');
  if (whole.length > 16) return false;
  return BigInt(whole) < 1000000n || (BigInt(whole) === 1000000n && !/[1-9]/.test(fraction));
}
export const formatTokens = (value: number | null) => value === null ? 'Không có dữ liệu' : value.toLocaleString('vi-VN');
export const formatCompanyTime = (value: string) => new Date(value).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' });
