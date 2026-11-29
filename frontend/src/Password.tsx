import { useState, type FormEvent } from 'react';
import type { API } from './api';
import { ErrorBox, Heading } from './ui';

export function PasswordSettings({ api, forced = false, changed }: { api: API; forced?: boolean; changed: () => void }) {
  const [current, setCurrent] = useState(''), [password, setPassword] = useState(''), [confirmation, setConfirmation] = useState('');
  const [error, setError] = useState(''), [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (password !== confirmation) { setError('两次新密码不一致。'); return; }
    setBusy(true); setError('');
    try {
      await api.post('auth/password', { current_password: current, password });
      setCurrent(''); setPassword(''); setConfirmation('');
      changed();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <><Heading title={forced ? '请修改初始密码' : '个人账户'} description="验证当前密码后设置新密码。成功后所有旧会话失效，请使用新密码重新登录。"/>
    <section className="panel"><form className="form-body" onSubmit={submit}>
      <label className="field"><span>当前密码</span><input type="password" autoComplete="current-password" required maxLength={256} value={current} onChange={e => setCurrent(e.target.value)}/></label>
      <label className="field"><span>新密码</span><input type="password" autoComplete="new-password" required minLength={12} maxLength={256} value={password} onChange={e => setPassword(e.target.value)}/></label>
      <label className="field"><span>确认新密码</span><input type="password" autoComplete="new-password" required minLength={12} maxLength={256} value={confirmation} onChange={e => setConfirmation(e.target.value)}/></label>
      <ErrorBox message={error}/><button className="button primary" disabled={busy}>{busy ? '正在修改…' : '修改密码并重新登录'}</button>
      <p className="form-note">忘记当前密码时，请联系部署管理员重置。</p>
    </form></section></>;
}
