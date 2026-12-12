"""Apply the posting allowance to persisted review and submission counts."""


FREE_POSTS = 1


def remaining_posts(balance):
    """Count the initial post and earned posts that the member has not used."""
    return max(0, balance["given"] + FREE_POSTS - balance["posted"])
