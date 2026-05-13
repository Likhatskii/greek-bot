class SRS:
    """SM-2 Spaced Repetition Algorithm"""

    def update(self, easiness: float, interval: int, repetitions: int, rating: int):
        """
        rating: 0=blackout, 1=wrong, 2=wrong but familiar, 3=correct with difficulty,
                4=correct, 5=perfect
        Returns: (new_easiness, new_interval, new_repetitions)
        """
        if rating < 3:
            # Failed — reset
            return easiness, 1, 0

        # Update easiness factor
        new_ef = easiness + (0.1 - (5 - rating) * (0.08 + (5 - rating) * 0.02))
        new_ef = max(1.3, new_ef)

        # Update interval
        if repetitions == 0:
            new_interval = 1
        elif repetitions == 1:
            new_interval = 6
        else:
            new_interval = round(interval * new_ef)

        return new_ef, new_interval, repetitions + 1
