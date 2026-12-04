import { NavLink, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth';
import NotificationBell from './NotificationBell';
import Toaster from './Toaster';
import Assistant from './Assistant';

const NAV = {
  student: [
    { to: '/seats', label: 'Seats' },
    { to: '/pass', label: 'My pass' },
    { to: '/books', label: 'Books' },
    { to: '/insights', label: 'Insights' },
    { to: '/report', label: 'Report issue' },
  ],
  gate: [{ to: '/gate', label: 'Gate scanner' }],
  admin: [
    { to: '/dashboard', label: 'Dashboard' },
    { to: '/seats', label: 'Floor' },
    { to: '/gate', label: 'Gate scanner' },
  ],
};

export default function Layout({ children }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const links = NAV[user.role] || [];

  const signOut = () => {
    logout();
    navigate('/login');
  };

  return (
    <div className="shell">
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="topbar">
        <div className="topbar-inner">
          <NavLink to={links[0]?.to || '/'} className="brand" aria-label="SLMS home">
            <span className="brand-mark" aria-hidden="true">
              <i />
              <i />
              <i />
              <i />
            </span>
            <span className="brand-text">
              <strong>SLMS</strong>
              <small>Nava Nalanda Central Library</small>
            </span>
          </NavLink>
          <nav className="mainnav" aria-label="Main">
            {links.map((link) => (
              <NavLink key={link.to} to={link.to}>{link.label}</NavLink>
            ))}
          </nav>
          <div className="topbar-user">
            <NotificationBell />
            <NavLink to="/account" className="user-chip" title="Account">
              {user.display_name}
            </NavLink>
            <button type="button" className="btn-quiet on-dark" onClick={signOut}>Sign out</button>
          </div>
        </div>
      </header>
      <main id="main" className="page">{children}</main>
      <Toaster />
      <Assistant />
    </div>
  );
}
