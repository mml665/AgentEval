import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

export function SafeMarkdown({text}:{text:string}){
  return <div className="answer-markdown"><Markdown remarkPlugins={[remarkGfm]} skipHtml
    urlTransform={url=>/^(https?:\/\/|#)/i.test(url)?url:''}
    components={{
      h1:({children})=><h4>{children}</h4>,h2:({children})=><h4>{children}</h4>,h3:({children})=><h5>{children}</h5>,
      a:({href,children})=>href?<a href={href} target={href.startsWith('#')?undefined:'_blank'} rel="noopener noreferrer">{children}</a>:<span>{children}</span>,
      img:({alt})=><span className="muted">［外部图片未加载：{alt||'无文字说明'}］</span>,
      table:({children})=><div className="markdown-table"><table>{children}</table></div>,
    }}>{text}</Markdown></div>;
}
