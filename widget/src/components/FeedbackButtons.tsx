import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useId, useState } from "react";
import type { Rating } from "../state/types";

type Props = {
  rating: Rating | null;
  onRate(rating: -1 | 1, comment: string): Promise<boolean>;
};

export function FeedbackButtons({ rating, onRate }: Props) {
  const commentId = useId();
  const [selectedRating, setSelectedRating] = useState<-1 | 1 | null>(null);
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const activeRating = selectedRating ?? rating;

  async function submitFeedback(): Promise<void> {
    if (selectedRating === null || submitting) return;
    setSubmitting(true);
    const saved = await onRate(selectedRating, comment.trim());
    setSubmitting(false);
    setSubmitted(saved);
  }

  return (
    <>
      <div className="feedback-actions" aria-label="Rate this response">
        <button
          aria-label="Helpful response"
          aria-pressed={activeRating === 1}
          className="icon-button"
          onClick={() => {
            setSelectedRating(1);
            setSubmitted(false);
          }}
          type="button"
        >
          <ThumbsUp aria-hidden="true" size={18} />
        </button>
        <button
          aria-label="Not helpful response"
          aria-pressed={activeRating === -1}
          className="icon-button"
          onClick={() => {
            setSelectedRating(-1);
            setSubmitted(false);
          }}
          type="button"
        >
          <ThumbsDown aria-hidden="true" size={18} />
        </button>
      </div>
      {selectedRating !== null && !submitted && (
        <div className="feedback-form">
          <label htmlFor={commentId}>Optional comment (up to 500 characters)</label>
          <textarea
            id={commentId}
            maxLength={500}
            onChange={(event) => setComment(event.currentTarget.value)}
            value={comment}
          />
          <span className="feedback-counter" aria-live="polite">
            {comment.length} / 500
          </span>
          <button
            className="text-action"
            disabled={submitting}
            onClick={() => void submitFeedback()}
            type="button"
          >
            {submitting ? "Sending..." : "Send feedback"}
          </button>
        </div>
      )}
      {submitted && <p className="feedback-thanks" aria-live="polite">Thanks for the feedback.</p>}
    </>
  );
}
