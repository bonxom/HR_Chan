import React from 'react';
import { CheckCircle2 } from 'lucide-react';
import { Modal } from '../../shared/components/ui/Modal';
import { Button } from '../../shared/components/ui/Button';
import { OtpModal } from './OtpModal';
import { ApplyFormStep } from './ApplyFormStep';
import { JobSelectionStep } from './JobSelectionStep';
import { useApplyFlow, type TargetJob } from './useApplyFlow';

interface ApplyModalProps {
  isOpen: boolean;
  onClose: () => void;
  preselectedJob?: TargetJob | null;
}

export const ApplyModal: React.FC<ApplyModalProps> = ({ isOpen, onClose, preselectedJob }) => {
  const flow = useApplyFlow({ isOpen, onClose, preselectedJob });
  const { step, submission, targetJob, otp, email, agreedMonths, created, close } = flow;

  return (
    <>
      <Modal isOpen={isOpen && step !== 'OTP'} onClose={close} title="Nộp hồ sơ ứng tuyển" maxWidth="2xl">
        <div id="apply-top" tabIndex={-1} className="space-y-5 outline-none">
          {step === 'FORM' && <ApplyFormStep flow={flow} preselectedJob={preselectedJob} />}

          {step === 'JOB' && <JobSelectionStep flow={flow} preselectedJob={preselectedJob} />}

          {step === 'DONE' && created && (
            <div className="text-center py-4 space-y-4">
              <div className="w-16 h-16 bg-emerald-100 text-emerald-600 rounded-full flex items-center justify-center mx-auto">
                <CheckCircle2 className="w-10 h-10" />
              </div>
              <h3 className="text-xl font-bold text-slate-900">Đã nhận hồ sơ</h3>
              <p className="text-sm text-slate-600 max-w-md mx-auto leading-relaxed">{created.message}</p>
              <p className="text-xs text-slate-500">
                Mã hồ sơ: <span className="font-mono font-bold text-slate-800">#{created.applicationId}</span>
              </p>
              <Button onClick={close} className="w-full max-w-xs mx-auto">
                Đóng
              </Button>
            </div>
          )}
        </div>
      </Modal>

      {isOpen && step === 'OTP' && submission && targetJob && otp && agreedMonths !== null && (
        <OtpModal
          isOpen
          email={email.trim()}
          submissionId={submission.submissionId}
          submissionToken={submission.submissionToken}
          jobId={targetJob.id}
          retentionMonths={agreedMonths}
          expiresAt={otp.expiresAt}
          resendAvailableAt={otp.resendAvailableAt}
          onClose={close}
          onSubmitted={flow.handleOtpSubmitted}
        />
      )}
    </>
  );
};
