import { useAuth } from '@/features/auth/AuthProvider';
import { Button } from '@/shared/components/ui/Button';
import { describeApplicationError } from './api';

export function QueryFeedback({
  loading,
  error,
  retry,
}: {
  loading: boolean;
  error: unknown;
  retry: () => void;
}) {
  const { status } = useAuth();
  if (status === 'anonymous' || status === 'unsupported')
    return (
      <p role="alert" className="p-4 text-sm text-rose-700">
        Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.
      </p>
    );
  if (error)
    return (
      <div
        role="alert"
        className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800"
      >
        <span>{describeApplicationError(error)}</span>
        <Button variant="outline" size="sm" onClick={retry}>
          Thử lại
        </Button>
      </div>
    );
  if (loading)
    return (
      <p role="status" className="p-6 text-center text-sm text-slate-500">
        Đang tải hồ sơ...
      </p>
    );
  return null;
}
