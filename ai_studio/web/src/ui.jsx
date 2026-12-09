import React from 'react';
import { Film } from 'lucide-react';

export const titleCase = value => (value || '').replaceAll('_', ' ').replaceAll('-', ' ')
  .replace(/^./, character => character.toUpperCase());
export function Button({ children, icon: Icon, appearance = 'secondary', ...props }) {
  return <button type="button" className={`button ${appearance}`} {...props}>
    {Icon && <Icon size={16} aria-hidden="true" />}{children}
  </button>;
}

export function Empty({ icon: Icon = Film, title, text, children }) {
  return <div className="empty"><div className="empty-icon"><Icon size={21}/></div>
    <strong>{title}</strong><p>{text}</p>{children}</div>;
}

export function Status({ status }) {
  return <span className={`status status-${status}`}><i/>{titleCase(status)}</span>;
}

export function Note({ children, error = false }) {
  return <div role={error ? 'alert' : 'status'} className={`note ${error ? 'error' : ''}`}>{children}</div>;
}

