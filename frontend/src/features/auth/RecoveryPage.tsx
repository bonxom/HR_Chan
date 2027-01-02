import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { MailCheck } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { Input } from "@/shared/components/ui/Input";
import { ApiError } from "@/shared/services/client";
import { completePasswordOtp, requestPasswordRecovery } from "./api";
import { AmbientBackdrop } from "@/shared/components/ui/Glass";
import { useAuth } from "./AuthProvider";

export function RecoveryPage() {
  const { status, logout } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [throttled, setThrottled] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const [otp, setOtp] = useState(false);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");

  async function goToLogin() {
    setSubmitting(true);
    if (status !== "anonymous") await logout();
    navigate("/login", { replace: true });
  }

  async function submitOtp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      await completePasswordOtp(email.trim(), code, password);
      setCode("");
      setPassword("");
      setDone(true);
    } catch (failure) {
      setError(
        failure instanceof ApiError && failure.status === 429
          ? "Bạn đã thử quá nhiều lần. Vui lòng thử lại sau."
          : "Không thể đặt mật khẩu. Kiểm tra mã OTP hoặc gửi lại yêu cầu.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!email.trim()) return;
    setSubmitting(true);
    setThrottled(false);
    setError("");
    try {
      const result = await requestPasswordRecovery(email.trim());
      setOtp(result.method === "otp");
      setSubmitted(true);
    } catch (error) {
      // The response stays generic; only an IP-level throttle is exposed.
      if (error instanceof ApiError && error.status === 429) {
        setThrottled(true);
        setSubmitted(true);
      } else {
        setError("Không thể gửi yêu cầu. Vui lòng thử lại sau.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="relative isolate min-h-screen flex items-center justify-center bg-canvas p-6">
      <AmbientBackdrop />
      <Card className="w-full max-w-md p-8">
        <h1 className="text-xl font-extrabold text-slate-900">Khôi phục mật khẩu</h1>
        <p className="mt-1 text-sm text-slate-500">
          Nhập email công ty để nhận hướng dẫn đặt
          lại mật khẩu.
        </p>

        {error && (
          <p role="alert" className="mt-3 text-sm text-rose-700">{error}</p>
        )}
        {done ? (
          <div className="mt-6 space-y-4">
            <p role="status">Đã đặt mật khẩu.</p>
            <Button onClick={goToLogin} isLoading={submitting}>
              Đi tới đăng nhập
            </Button>
          </div>
        ) : submitted ? (
          <div className="mt-6 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
            <div className="flex items-start gap-2.5">
              <MailCheck className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
              <p className="text-sm text-emerald-900" role="status">
                Nếu email hợp lệ và tài khoản được phép đặt mật khẩu, hướng dẫn khôi phục sẽ được
                gửi. Hãy kiểm tra hộp thư nội bộ của bạn.
              </p>
            </div>
            {otp && (
              <form onSubmit={submitOtp} className="mt-4 space-y-3">
                <Input
                  label="Mã OTP"
                  type="password"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  required
                  pattern="[0-9]{6}"
                  maxLength={6}
                  disabled={submitting}
                  value={code}
                  onChange={(event) => setCode(event.target.value)}
                />
                <Input
                  label="Mật khẩu mới"
                  type="password"
                  autoComplete="new-password"
                  required
                  minLength={8}
                  maxLength={128}
                  disabled={submitting}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
                <Button type="submit" isLoading={submitting}>
                  Đặt mật khẩu
                </Button>
              </form>
            )}
            {throttled && (
              <p className="mt-2 text-xs text-amber-700">
                Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau ít phút.
              </p>
            )}
            <div className="mt-4 flex items-center gap-4 text-xs">
              <Link to="/login" className="font-semibold text-emerald-700 hover:underline">
                Quay lại đăng nhập
              </Link>
              <button
                type="button"
                className="text-slate-600 hover:text-slate-900"
                disabled={submitting}
                onClick={() => {
                  setSubmitted(false);
                  setOtp(false);
                  setCode("");
                  setPassword("");
                  setError("");
                }}
              >
                Gửi lại yêu cầu khác
              </button>
            </div>
          </div>
        ) : (
          <form className="mt-6 space-y-4" onSubmit={handleSubmit} noValidate>
            <Input
              label="Email công việc"
              name="email"
              type="email"
              autoComplete="username"
              placeholder="ten.ban@example.com"
              value={email}
              disabled={submitting}
              onChange={(event) => setEmail(event.target.value)}
            />
            <Button type="submit" isLoading={submitting} className="w-full">
              Gửi yêu cầu
            </Button>
            <Link to="/login" className="block text-center text-xs font-semibold text-slate-600 hover:text-slate-900">
              &larr; Quay lại đăng nhập
            </Link>
          </form>
        )}
      </Card>
    </div>
  );
}
