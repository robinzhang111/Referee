import { useState } from 'react'
import { Clapperboard } from 'lucide-react'
import { clipThumbnailURL } from '../api'
import type { ClipOut } from '../types/api'

export default function ClipThumbnail({ clip }: { clip: ClipOut }) {
  const url = clipThumbnailURL(clip), [failedURL, setFailedURL] = useState('')
  return <span className="clip-thumbnail" role="img" aria-label={`片段缩略图 ${clip.title || '未命名片段'}`}>
    {clip.status === 'ready' && failedURL !== url ? <img alt="" loading="lazy" src={url} onError={() => setFailedURL(url)} /> : <Clapperboard className="clip-thumbnail-placeholder" size={28} aria-hidden="true" />}
  </span>
}
