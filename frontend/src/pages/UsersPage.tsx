import { useEffect, useState } from 'react'

import {
  addUser,
  deleteUser,
  getAdminState,
  getSettings,
  listUsers,
  saveSharePointSettings,
} from '../api'
import { formatSyncTime } from '../ndp'
import { ROLE_LABELS, type Role, type SettingsView, type UserInfo } from '../types'

const GROUPS: { role: Role; label: string; hint: string }[] = [
  { role: 'SE', label: 'System Engineer', hint: 'Saves changes as "Save as SE"' },
  { role: 'TPM', label: 'TPM', hint: 'Saves changes as "Save as TPM"' },
  { role: 'DEV', label: 'Developer', hint: 'Saves changes as "Save as DEV"' },
]

export default function UsersPage() {
  const [users, setUsers] = useState<UserInfo[]>([])
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [role, setRole] = useState<Role>('SE')
  const [error, setError] = useState<string | null>(null)

  // The passphrase is held in memory only, so it is gone when the tab closes.
  const [adminKey, setAdminKey] = useState('')
  const [keyConfigured, setKeyConfigured] = useState(true)
  const [unlocking, setUnlocking] = useState(false)
  const [typedKey, setTypedKey] = useState('')

  const unlocked = adminKey !== ''

  // SharePoint location: the link people open in a browser, and the synced folder
  // the platform reads and writes.
  const [settings, setSettings] = useState<SettingsView | null>(null)
  const [spDraft, setSpDraft] = useState<{ url: string; dir: string } | null>(null)
  const [spBusy, setSpBusy] = useState(false)
  const [spNote, setSpNote] = useState<string | null>(null)

  const saveSharePoint = async (reset = false) => {
    if (!spDraft) return
    setSpBusy(true)
    setError(null)
    try {
      const s = await saveSharePointSettings(
        adminKey,
        reset ? '' : spDraft.url.trim(),
        reset ? '' : spDraft.dir.trim(),
      )
      setSettings(s)
      setSpDraft(null)
      setSpNote(reset ? 'Back to the defaults.' : 'Saved. The Updater uses it from now on.')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSpBusy(false)
    }
  }

  const load = () =>
    listUsers()
      .then(setUsers)
      .catch((e) => setError((e as Error).message))

  useEffect(() => {
    load()
    getSettings()
      .then(setSettings)
      .catch((e) => setError((e as Error).message))
    getAdminState()
      .then((s) => setKeyConfigured(s.configured))
      .catch(() => setKeyConfigured(false))
  }, [])

  const unlock = async () => {
    setError(null)
    try {
      const state = await getAdminState(typedKey)
      if (!state.unlocked) {
        setError('Wrong admin passphrase.')
        return
      }
      setAdminKey(typedKey)
      setTypedKey('')
      setUnlocking(false)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const submit = async () => {
    setError(null)
    try {
      await addUser(email.trim(), name.trim(), role, adminKey)
      setEmail('')
      setName('')
      load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const remove = async (user: UserInfo) => {
    if (!window.confirm(`Remove ${user.email} from ${ROLE_LABELS[user.role]}?`)) return
    try {
      await deleteUser(user.id, adminKey)
      load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="page">
      <div className="toolbar">
        <strong>Users and groups</strong>
        <span className="muted">
          Group membership decides which Save button a person sees when they edit a table.
        </span>
        <div className="admin-lock">
          {unlocked ? (
            <>
              <span className="badge editing">Admin unlocked</span>
              <button onClick={() => setAdminKey('')}>Lock</button>
            </>
          ) : unlocking ? (
            <>
              <input
                autoFocus
                type="password"
                placeholder="Admin passphrase"
                value={typedKey}
                onChange={(e) => setTypedKey(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') unlock()
                  if (e.key === 'Escape') setUnlocking(false)
                }}
              />
              <button className="primary" onClick={unlock} disabled={!typedKey}>
                Unlock
              </button>
              <button onClick={() => setUnlocking(false)}>Cancel</button>
            </>
          ) : (
            <button onClick={() => setUnlocking(true)} disabled={!keyConfigured}>
              Unlock admin
            </button>
          )}
        </div>
      </div>

      {!keyConfigured && (
        <div className="error">
          No admin passphrase is set, so groups cannot be changed. Add ADMIN_KEY=... to
          backlog_manager/backend/.env and restart the API.
        </div>
      )}

      {unlocked ? (
        <div className="card" style={{ padding: 14 }}>
          <div className="toolbar">
            <input
              placeholder="name@tdsynnex.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              style={{ minWidth: 260 }}
            />
            <input
              placeholder="Full name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              style={{ minWidth: 200 }}
            />
            <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {GROUPS.map((g) => (
                <option key={g.role} value={g.role}>
                  {g.label}
                </option>
              ))}
            </select>
            <button className="primary" onClick={submit} disabled={!email.trim()}>
              Add to group
            </button>
          </div>
        </div>
      ) : (
        keyConfigured && (
          <div className="muted">
            This list is read-only. Click "Unlock admin" and enter the passphrase to add or
            remove members.
          </div>
        )
      )}

      {error && <div className="error">{error}</div>}

      <div className="group-grid">
        {GROUPS.map((g) => {
          const members = users.filter((u) => u.role === g.role)
          return (
            <div className="card report-card" key={g.role}>
              <h2>{g.label}</h2>
              <div className="meta">{g.hint}</div>
              {members.length === 0 && <div className="muted">No members yet.</div>}
              {members.map((u) => (
                <div className="member" key={u.id}>
                  <div>
                    <strong>{u.name || u.email}</strong>
                    {u.name && <div className="muted">{u.email}</div>}
                  </div>
                  {unlocked && <button onClick={() => remove(u)}>Remove</button>}
                </div>
              ))}
            </div>
          )
        })}
      </div>

      {settings && (
        <div className="card sharepoint-settings">
          <h2>SharePoint location</h2>
          <div className="meta">
            Where the quarter's working spreadsheets live. Use <code>{'{quarter}'}</code> in the
            link for the quarter (e.g. 2027Q1).
            {settings.sharepoint_updated_at &&
              ` Last changed ${formatSyncTime(settings.sharepoint_updated_at)}.`}
          </div>

          {spDraft ? (
            <div className="settings-form">
              <label>
                <span>SharePoint link (opens in a browser)</span>
                <input
                  value={spDraft.url}
                  onChange={(e) => setSpDraft({ ...spDraft, url: e.target.value })}
                  placeholder={settings.sharepoint_web_url_default}
                />
              </label>
              <label>
                <span>
                  Synced folder on this PC (the GL_BL folder from SharePoint &gt; Add shortcut to
                  My files). Leave empty to find it automatically.
                </span>
                <input
                  value={spDraft.dir}
                  onChange={(e) => setSpDraft({ ...spDraft, dir: e.target.value })}
                  placeholder={settings.sharepoint_dir_default || 'Found automatically'}
                />
              </label>
              <div className="edit-bar">
                <button className="primary" onClick={() => saveSharePoint()} disabled={spBusy}>
                  {spBusy ? 'Saving...' : 'Save'}
                </button>
                <button onClick={() => setSpDraft(null)} disabled={spBusy}>
                  Cancel
                </button>
                <button onClick={() => saveSharePoint(true)} disabled={spBusy}>
                  Reset to defaults
                </button>
              </div>
            </div>
          ) : (
            <dl className="settings-list">
              <dt>SharePoint link</dt>
              <dd>
                <a href={settings.sharepoint_web_url} target="_blank" rel="noreferrer">
                  {settings.sharepoint_web_url}
                </a>
                {settings.sharepoint_web_url === settings.sharepoint_web_url_default && (
                  <span className="muted"> (default)</span>
                )}
              </dd>
              <dt>Synced folder</dt>
              <dd>
                {settings.sharepoint_folder_found ?? (
                  <span className="error-text">Not found on this PC</span>
                )}
                <span className="muted">
                  {settings.sharepoint_dir ? ' (set here)' : ' (found automatically)'}
                </span>
              </dd>
            </dl>
          )}

          {!spDraft && (
            <div className="edit-bar">
              <button
                onClick={() => {
                  setSpNote(null)
                  setSpDraft({ url: settings.sharepoint_web_url, dir: settings.sharepoint_dir })
                }}
                disabled={!unlocked}
                title={unlocked ? '' : 'Unlock admin to change it'}
              >
                Change
              </button>
              {!unlocked && <span className="muted">Unlock admin to change it.</span>}
              {spNote && <span className="muted">{spNote}</span>}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
