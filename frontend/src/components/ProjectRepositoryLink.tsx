import { PROJECT_REPOSITORY_URL } from '../config/project'

export function ProjectRepositoryLink() {
  const icon = (
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M7 17 17 7M7 7h10v10" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )

  if (PROJECT_REPOSITORY_URL) {
    return (
      <a
        className="repository-link"
        href={PROJECT_REPOSITORY_URL}
        target="_blank"
        rel="noopener noreferrer"
        aria-label="GitHub 仓库（新标签页）"
        title="查看项目介绍与使用说明（新标签页）"
      >
        GitHub 仓库{icon}
      </a>
    )
  }

  return (
    <button type="button" className="repository-link" disabled title="仓库尚未上传，链接待补充">
      GitHub 仓库<span className="repository-status">待上传</span>{icon}
    </button>
  )
}
