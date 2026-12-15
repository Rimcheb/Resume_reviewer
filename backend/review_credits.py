"""Apply the posting allowance to persisted review and submission counts."""


FREE_POSTS = 1


def remaining_posts(balance):
    """Count the starting posts and earned reviews that the member can still use."""
    return max(0, FREE_POSTS + balance["given"] - balance["posted"])
