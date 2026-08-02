import * as React from 'react'
import { Commit } from '../../models/commit'
import { GitHubRepository } from '../../models/github-repository'
import { IAvatarUser, getAvatarUsersForCommit } from '../../models/avatar'
import { AvatarStack } from '../lib/avatar-stack'
import { Account } from '../../models/account'
import { Emoji } from '../../lib/emoji'
import { RichText } from '../lib/rich-text'
import { RelativeTime } from '../relative-time'

interface IComicCommitListItemProps {
  readonly gitHubRepository: GitHubRepository | null
  readonly commit: Commit
  readonly emoji: Map<string, Emoji>
  readonly accounts: ReadonlyArray<Account>
}

interface IComicCommitListItemState {
  readonly avatarUsers: ReadonlyArray<IAvatarUser>
}

/** Renders a single commit as a comic-strip panel with a speech bubble. */
export class ComicCommitListItem extends React.PureComponent<
  IComicCommitListItemProps,
  IComicCommitListItemState
> {
  public constructor(props: IComicCommitListItemProps) {
    super(props)

    this.state = {
      avatarUsers: getAvatarUsersForCommit(
        props.gitHubRepository,
        props.commit
      ),
    }
  }

  public componentWillReceiveProps(nextProps: IComicCommitListItemProps) {
    if (nextProps.commit !== this.props.commit) {
      this.setState({
        avatarUsers: getAvatarUsersForCommit(
          nextProps.gitHubRepository,
          nextProps.commit
        ),
      })
    }
  }

  public render() {
    const { commit, emoji } = this.props
    const {
      author: { date },
    } = commit

    const hasEmptySummary = commit.summary.length === 0
    const commitSummary = hasEmptySummary
      ? 'Empty commit message'
      : commit.summary

    const authorName =
      this.state.avatarUsers[0]?.name ??
      this.state.avatarUsers[0]?.email ??
      commit.author.name

    return (
      <div className="comic-commit">
        <div className="comic-panel">
          <div className="comic-speech-bubble">
            <RichText
              className="comic-summary"
              emoji={emoji}
              text={commitSummary}
              renderUrlsAsLinks={false}
            />
          </div>
          <div className="comic-character">
            <AvatarStack
              users={this.state.avatarUsers}
              accounts={this.props.accounts}
              tooltip={false}
            />
            <div className="comic-byline">
              <span className="comic-author">{authorName}</span>
              <span className="comic-time">
                {' · '}
                <RelativeTime date={date} tooltip={false} />
              </span>
            </div>
          </div>
        </div>
      </div>
    )
  }
}
