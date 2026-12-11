"""Apply the posting allowance to persisted review and submission counts."""


def remaining_posts(balance):
    """Count the initial post and earned posts that the member has not used."""
    return max(0, balance["given"] + 1 - balance["posted"])
