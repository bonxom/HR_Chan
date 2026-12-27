import React, { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, type UseQueryResult } from '@tanstack/react-query';
import { useFocusFirstError } from '../jobs/useErrorFocus';
import { listPublicJobs } from '../jobs/publicApi';
import type { PublicJobPage } from '../jobs/publicTypes';
import { findJobMatches } from '../job-matching/api';
import type { JobMatchResult } from '../job-matching/types';
import { ApiError } from '../../shared/services/client';
import { createSubmission, getRetentionMonths, requestApplicationOtp } from './api';
import type { ApplicationCreated, OtpIssued, Submission, SubmissionInput } from './types';
import {
  APPLY_FIELD_ORDER,
  mapServerError,
  normalizePhone,
  validateApply,
  validateCvFile,
  type ApplyErrors,
  type ApplyField,
} from './validation';

export interface TargetJob {
  id: number;
  title: string;
}

export type Step = 'FORM' | 'JOB' | 'OTP' | 'DONE';

export const FIELD_IDS: Record<ApplyField, string> = {
  fullName: 'apply-full-name',
  email: 'apply-email',
  phone: 'apply-phone',
  file: 'apply-cv-file',
  consent: 'apply-consent',
  captcha: 'apply-captcha',
};

export interface ApplyFlow {
  step: Step;
  fullName: string;
  setFullName: React.Dispatch<React.SetStateAction<string>>;
  email: string;
  setEmail: React.Dispatch<React.SetStateAction<string>>;
  phone: string;
  setPhone: React.Dispatch<React.SetStateAction<string>>;
  file: File | null;
  needs: string;
  setNeeds: React.Dispatch<React.SetStateAction<string>>;
  captchaReset: number;
  setCaptchaToken: React.Dispatch<React.SetStateAction<string | null>>;
  errors: ApplyErrors;
  general: string;
  firstInvalid: ApplyField | undefined;
  clearError: (field: ApplyField) => void;
  describe: (field: ApplyField) => string | undefined;
  handleFileChange: (selected: File | null) => void;
  handleConsentChange: (checked: boolean) => void;
  policy: {
    isError: boolean;
    isFetching: boolean;
    refetch: () => Promise<unknown>;
  };
  retentionMonths: number | undefined;
  consent: boolean;
  agreedMonths: number | null;
  submission: Submission | null;
  chosenJobId: number | null;
  setChosenJobId: React.Dispatch<React.SetStateAction<number | null>>;
  showAllJobs: boolean;
  setShowAllJobs: React.Dispatch<React.SetStateAction<boolean>>;
  targetJob: TargetJob | null;
  otp: OtpIssued | null;
  created: ApplicationCreated | null;
  matchesQuery: UseQueryResult<JobMatchResult>;
  matchesExpired: boolean;
  showMatches: boolean;
  jobsQuery: UseQueryResult<PublicJobPage>;
  isBusy: boolean;
  isOtpPending: boolean;
  handleUpload: (event: React.FormEvent) => void;
  sendOtp: () => void;
  backToEdit: () => void;
  close: () => void;
  handleOtpSubmitted: (result: ApplicationCreated) => void;
}

export function useApplyFlow({
  isOpen,
  onClose,
  preselectedJob,
}: {
  isOpen: boolean;
  onClose: () => void;
  preselectedJob?: TargetJob | null;
}): ApplyFlow {
  const [step, setStep] = useState<Step>('FORM');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const [captchaReset, setCaptchaReset] = useState(0);
  const [errors, setErrors] = useState<ApplyErrors>({});
  const [general, setGeneral] = useState('');
  const [focusRequest, setFocusRequest] = useState(0);

  // Capability và OTP chỉ nằm trong bộ nhớ; mất khi đóng, quay lại sửa hoặc đổi liên hệ.
  const [submission, setSubmission] = useState<Submission | null>(null);
  const [chosenJobId, setChosenJobId] = useState<number | null>(null);
  // UC2.03: chưa chọn tin thì sau khi tải CV hiện việc làm phù hợp; có thể xem tất cả vị trí.
  const [needs, setNeeds] = useState('');
  const [showAllJobs, setShowAllJobs] = useState(false);
  const [targetJob, setTargetJob] = useState<TargetJob | null>(null);
  const [otp, setOtp] = useState<OtpIssued | null>(null);
  const [created, setCreated] = useState<ApplicationCreated | null>(null);

  // Câu đồng ý phải nêu đúng thời hạn đang cấu hình; chưa tải được thì chưa cho nộp.
  const policy = useQuery({
    queryKey: ['application-policy'],
    queryFn: getRetentionMonths,
    enabled: isOpen,
    staleTime: 0,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const retentionMonths = policy.isError ? undefined : policy.data;
  // Đồng ý gắn với số tháng đã hiện; số tháng đổi thì phải đồng ý lại.
  const [agreedMonths, setAgreedMonths] = useState<number | null>(null);
  const consent = retentionMonths !== undefined && agreedMonths === retentionMonths;

  const firstInvalid = APPLY_FIELD_ORDER.find((field) => errors[field]);
  useFocusFirstError(focusRequest, firstInvalid ? FIELD_IDS[firstInvalid] : undefined, 'apply-summary');

  // Mỗi lần đóng/quay lại/đặt lại tăng thế hệ; phản hồi của thế hệ cũ bị bỏ qua hoàn toàn.
  const generation = useRef(0);

  const reset = () => {
    generation.current += 1;
    // Tách khỏi yêu cầu đang bay: trạng thái pending cũ không chặn form mới (callback cũ bị bỏ qua).
    uploadMutation.reset();
    otpMutation.reset();
    setStep('FORM');
    setNeeds('');
    setShowAllJobs(false);
    setFullName('');
    setEmail('');
    setPhone('');
    setAgreedMonths(null);
    setFile(null);
    setCaptchaToken(null);
    setCaptchaReset((n) => n + 1);
    setErrors({});
    setGeneral('');
    setSubmission(null);
    setChosenJobId(null);
    setTargetJob(null);
    setOtp(null);
    setCreated(null);
  };

  useEffect(() => {
    if (!isOpen) reset();
  }, [isOpen]);

  const close = () => {
    reset();
    onClose();
  };

  const showErrors = (next: ApplyErrors, message = '') => {
    setErrors(next);
    setGeneral(message);
    setFocusRequest((n) => n + 1);
  };

  const consumeCaptcha = () => {
    // Token Turnstile chỉ dùng được một lần.
    setCaptchaToken(null);
    setCaptchaReset((n) => n + 1);
  };

  const otpMutation = useMutation({
    mutationFn: (variables: { sub: Submission; job: TargetJob; gen: number }) =>
      requestApplicationOtp({
        submissionId: variables.sub.submissionId,
        submissionToken: variables.sub.submissionToken,
        jobId: variables.job.id,
      }),
    onSuccess: (issued, variables) => {
      if (variables.gen !== generation.current) return;
      setTargetJob(variables.job);
      setOtp(issued);
      setGeneral('');
      setStep('OTP');
    },
    onError: (error, variables) => {
      if (variables.gen !== generation.current) return;
      // Giữ submission đã tải: người dùng thử gửi mã lại mà không phải tải CV lần nữa.
      setTargetJob(variables.job);
      setStep('JOB');
      setGeneral(mapServerError(error).general ?? mapServerError(error).fields.file ?? 'Không gửi được mã xác thực.');
    },
  });

  const uploadMutation = useMutation({
    mutationFn: ({ input }: { input: SubmissionInput; gen: number }) => createSubmission(input),
    onSuccess: (sub, variables) => {
      if (variables.gen !== generation.current) return;
      consumeCaptcha();
      setSubmission(sub);
      setErrors({});
      setGeneral('');
      if (preselectedJob) otpMutation.mutate({ sub, job: preselectedJob, gen: variables.gen });
      else setStep('JOB');
    },
    onError: (error, variables) => {
      if (variables.gen !== generation.current) return;
      consumeCaptcha();
      const { fields, general: message } = mapServerError(error);
      showErrors(fields, message ?? '');
    },
  });

  const handleUpload = (event: React.FormEvent) => {
    event.preventDefault();
    if (uploadMutation.isPending || otpMutation.isPending || retentionMonths === undefined) return;
    const found = validateApply({ fullName, email, phone, file, consent, captchaToken });
    if (Object.keys(found).length > 0 || !file || !captchaToken) {
      showErrors(found);
      return;
    }
    setErrors({});
    setGeneral('');
    uploadMutation.mutate({
      gen: generation.current,
      input: {
        fullName: fullName.trim(),
        email: email.trim(),
        phone: normalizePhone(phone),
        consent,
        captchaToken,
        file,
      },
    });
  };

  const matchesQuery = useQuery({
    queryKey: ['job-matches', submission?.submissionId],
    queryFn: () =>
      findJobMatches({
        submissionId: submission!.submissionId,
        submissionToken: submission!.submissionToken,
        needs,
      }),
    enabled: isOpen && step === 'JOB' && !preselectedJob && submission !== null,
    staleTime: Infinity,
    gcTime: 0,
  });
  const matchesExpired = matchesQuery.error instanceof ApiError && matchesQuery.error.status === 403;
  const showMatches = !showAllJobs && matchesQuery.isSuccess;

  const jobsQuery = useQuery({
    queryKey: ['public-jobs', 'apply-picker'],
    queryFn: ({ signal }) => listPublicJobs({ page: 1, pageSize: 50 }, signal),
    // Danh sách đầy đủ chỉ tải khi ứng viên muốn xem tất cả hoặc không gợi ý được.
    enabled:
      isOpen && step === 'JOB' && !preselectedJob && !matchesExpired && (showAllJobs || matchesQuery.isError),
  });

  const sendOtp = () => {
    const matched = matchesQuery.data?.items.find((item) => item.jobId === chosenJobId);
    const job =
      preselectedJob ??
      (matched ? { id: matched.jobId, title: matched.title } : null) ??
      jobsQuery.data?.items.find((item) => item.id === chosenJobId) ??
      null;
    if (!submission) return;
    if (!job) {
      setGeneral('Vui lòng chọn một vị trí ứng tuyển.');
      return;
    }
    if (otpMutation.isPending) return;
    setGeneral('');
    otpMutation.mutate({
      sub: submission,
      job: { id: job.id, title: job.title },
      gen: generation.current,
    });
  };

  const backToEdit = () => {
    // Liên hệ có thể đổi: bỏ submission cũ, bắt buộc tải CV và CAPTCHA lại.
    generation.current += 1;
    otpMutation.reset();
    setSubmission(null);
    setChosenJobId(null);
    setShowAllJobs(false);
    setGeneral('');
    setStep('FORM');
  };

  const clearError = (field: ApplyField) => setErrors((current) => ({ ...current, [field]: undefined }));
  const describe = (field: ApplyField) => (errors[field] ? `${FIELD_IDS[field]}-error` : undefined);
  const isBusy = uploadMutation.isPending || otpMutation.isPending;

  const handleFileChange = (selected: File | null) => {
    setFile(selected);
    // Kiểm tra ngay khi chọn để lỗi hiện đúng dưới ô tệp.
    const problem = selected ? validateCvFile(selected) : undefined;
    setErrors((current) => ({ ...current, file: problem }));
  };

  const handleConsentChange = (checked: boolean) => {
    setAgreedMonths(checked && retentionMonths !== undefined ? retentionMonths : null);
    clearError('consent');
  };

  // Thế hệ của OtpModal đang render; callback nộp hồ sơ đến muộn từ luồng cũ sẽ không khớp.
  const otpGeneration = generation.current;
  const handleOtpSubmitted = (result: ApplicationCreated) => {
    if (otpGeneration !== generation.current) return;
    setCreated(result);
    setSubmission(null);
    setOtp(null);
    setStep('DONE');
  };

  return {
    step,
    fullName,
    setFullName,
    email,
    setEmail,
    phone,
    setPhone,
    file,
    needs,
    setNeeds,
    captchaReset,
    setCaptchaToken,
    errors,
    general,
    firstInvalid,
    clearError,
    describe,
    handleFileChange,
    handleConsentChange,
    policy,
    retentionMonths,
    consent,
    agreedMonths,
    submission,
    chosenJobId,
    setChosenJobId,
    showAllJobs,
    setShowAllJobs,
    targetJob,
    otp,
    created,
    matchesQuery,
    matchesExpired,
    showMatches,
    jobsQuery,
    isBusy,
    isOtpPending: otpMutation.isPending,
    handleUpload,
    sendOtp,
    backToEdit,
    close,
    handleOtpSubmitted,
  };
}

