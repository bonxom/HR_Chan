import type { FC } from 'react';
import { Badge } from '@/shared/components/ui/Badge';
import type { Interview, InterviewStatus } from './types';

const STATUS_BADGE: Record<InterviewStatus, { label: string; variant: 'success' | 'warning' | 'danger' | 'info' | 'neutral' }> = {
  SCHEDULED: { label: 'Chờ ứng viên xác nhận', variant: 'info' },
  CONFIRMED: { label: 'Đã xác nhận', variant: 'success' },
  RESCHEDULE_REQUESTED: { label: 'Xin đổi lịch', variant: 'warning' },
  CANCELLED: { label: 'Đã hủy', variant: 'danger' },
  COMPLETED: { label: 'Đã phỏng vấn', variant: 'neutral' },
};

export const InterviewStatusBadge: FC<{ status: InterviewStatus }> = ({ status }) => (
  <Badge variant={STATUS_BADGE[status].variant} size="sm">
    {STATUS_BADGE[status].label}
  </Badge>
);

const timeFormatter = new Intl.DateTimeFormat('vi-VN', { hour: '2-digit', minute: '2-digit' });

export function formatInterviewTime(item: Pick<Interview, 'startAt' | 'endAt'>) {
  return `${timeFormatter.format(new Date(item.startAt))}–${timeFormatter.format(new Date(item.endAt))}`;
}
