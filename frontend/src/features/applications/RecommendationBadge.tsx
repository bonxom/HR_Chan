import { Badge } from '@/shared/components/ui/Badge';
import type { Recommendation } from './types';
const badges = {
  INVITE_RECOMMENDED: { label: '✨ Gợi ý: Mời phỏng vấn', variant: 'success' },
  LOW_SCORE: { label: '⛔ Điểm thấp', variant: 'danger' },
  CONSIDER: { label: '⚠ Cần cân nhắc', variant: 'warning' },
  REVIEW_REQUIRED: { label: 'Cần HR đánh giá', variant: 'neutral' },
} as const;
export function RecommendationBadge({ recommendation }: { recommendation: Recommendation }) {
  const badge = badges[recommendation];
  return <Badge variant={badge.variant}>{badge.label}</Badge>;
}
