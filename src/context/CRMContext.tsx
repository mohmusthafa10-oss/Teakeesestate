import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { crmService } from '../services/crmService';
import { apiClient } from '../services/apiClient';
import { formatFileSize } from '../utils/formatters';
import { CRMDatabase, RoutePage, User } from '../types/crm';

export interface RouteState {
  page: RoutePage;
  id?: string;
  filterStatus?: string;
  filterCategory?: string;
  filterAging?: string;
  filterSource?: string;
  preselectedSellerId?: string;
}

export interface ToastMessage {
  id: string;
  type: 'success' | 'error' | 'info';
  message: string;
}

interface CRMContextValue {
  db: CRMDatabase;
  currentUser: User;
  isAuthenticated: boolean;
  isAdmin: boolean;
  route: RouteState;
  navigate: (next: RouteState, options?: { showLoader?: boolean }) => void;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  isLoading: boolean;
  setIsLoading: (loading: boolean) => void;
  withLoader: <T>(fn: () => Promise<T> | T, delayMs?: number) => Promise<T>;
  toasts: ToastMessage[];
  notify: (message: string, type?: ToastMessage['type']) => void;
  dismissToast: (id: string) => void;
  updateDb: (updater: (prev: CRMDatabase) => CRMDatabase, toastMsg?: string) => boolean;
  resetDemo: () => void;
  refreshDb: (roleOverride?: string) => Promise<void>;
  // Scoped datasets respecting Admin vs Agent role permissions
  visibleProperties: CRMDatabase['properties'];
  visibleSellers: CRMDatabase['sellers'];
  visibleLeads: CRMDatabase['leads'];
  visibleFollowUps: CRMDatabase['followUps'];
  visibleDeals: CRMDatabase['deals'];
}

const CRMContext = createContext<CRMContextValue | null>(null);

const VALID_PAGES: RoutePage[] = [
  'login',
  'profile',
  'dashboard',
  'properties',
  'property-detail',
  'register-property',
  'leads',
  'lead-detail',
  'sellers',
  'seller-detail',
  'running-properties',
  'follow-ups',
  'deals',
  'investments',
  'rentals',
  'reports',
  'settings',
  'public-submission',
  'admin-submissions',
];

function parseHashToRoute(): RouteState {
  const raw = window.location.hash.replace(/^#\/?/, '');
  if (!raw) return { page: 'dashboard' };
  const [segment, id] = raw.split('/');
  if (VALID_PAGES.includes(segment as RoutePage)) {
    return { page: segment as RoutePage, id };
  }
  return { page: 'dashboard' };
}

export const CRMProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [db, setDb] = useState<CRMDatabase>(() => crmService.createEmptyDatabase());
  const [route, setRoute] = useState<RouteState>(() => parseHashToRoute());
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const [authUser, setAuthUser] = useState<User | null>(null);
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(() => !!localStorage.getItem('crm_access_token'));

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const notify = useCallback(
    (message: string, type: ToastMessage['type'] = 'success') => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      setToasts((prev) => [...prev, { id, type, message }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 4000);
    },
    []
  );

  const navigate = useCallback(
    (next: RouteState, options?: { showLoader?: boolean }) => {
      const targetHash = next.id ? `#/${next.page}/${next.id}` : `#/${next.page}`;
      if (window.location.hash !== targetHash) {
        window.location.hash = targetHash;
      }
      if (options?.showLoader) {
        setIsLoading(true);
        window.setTimeout(() => {
          setRoute(next);
          window.scrollTo({ top: 0, behavior: 'smooth' });
          setIsLoading(false);
        }, 280);
      } else {
        setRoute(next);
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }
    },
    []
  );

  // Authenticate & restore session on initial mount
  useEffect(() => {
    let isMounted = true;
    const initAuth = async () => {
      const currentRoute = parseHashToRoute();
      const token = localStorage.getItem('crm_access_token');
      if (!token) {
        if (isMounted) {
          setIsAuthenticated(false);
          setAuthUser(null);
          setIsLoading(false);
          if (currentRoute.page !== 'public-submission' && window.location.hash !== '#/login') {
            navigate({ page: 'login' });
          } else {
            setRoute(currentRoute);
          }
        }
        return;
      }

      try {
        const user = await apiClient.getMe();
        if (isMounted) {
          setAuthUser(user);
          setIsAuthenticated(true);
          setIsLoading(false);
          refreshDb(user.role);
          if (currentRoute.page === 'login') {
            navigate({ page: 'dashboard' });
          } else if (currentRoute.page === 'admin-submissions' && user.role !== 'Admin') {
            notify('Admin privileges required to access submissions', 'error');
            navigate({ page: 'dashboard' });
          } else {
            setRoute(currentRoute);
          }
        }
      } catch (err) {
        apiClient.logout();
        if (isMounted) {
          setIsAuthenticated(false);
          setAuthUser(null);
          setIsLoading(false);
          if (currentRoute.page !== 'public-submission') {
            navigate({ page: 'login' });
          }
        }
      }
    };

    initAuth();
    return () => {
      isMounted = false;
    };
  }, []);

  // Sync document title with configurable agency name
  useEffect(() => {
    document.title = `${db.settings.agencyName} — Real Estate CRM`;
  }, [db.settings.agencyName]);

  // Listen to browser hash back/forward
  useEffect(() => {
    const handleHashChange = () => {
      const parsed = parseHashToRoute();
      const token = localStorage.getItem('crm_access_token');
      if (!token && parsed.page !== 'login' && parsed.page !== 'public-submission') {
        navigate({ page: 'login' });
      } else if (parsed.page === 'admin-submissions' && authUser && authUser.role !== 'Admin') {
        notify('Admin privileges required to access submissions', 'error');
        navigate({ page: 'dashboard' });
      } else {
        setRoute(parsed);
      }
    };
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, [navigate, authUser, notify]);

  const refreshDb = useCallback(async (roleOverride?: string) => {
    try {
      const effectiveRole = roleOverride || authUser?.role || 'Agent';
      const canAdmin = effectiveRole === 'Admin';
      const canAgent = effectiveRole === 'Admin' || effectiveRole === 'Agent';
      const canTelecallerOrAbove = effectiveRole === 'Admin' || effectiveRole === 'Agent' || effectiveRole === 'Telecaller';

      const results = await Promise.allSettled([
        canTelecallerOrAbove ? apiClient.getProperties({ page_size: 100 }) : Promise.resolve(null),
        canTelecallerOrAbove ? apiClient.getSellers({ page_size: 100 }) : Promise.resolve(null),
        canAgent ? apiClient.getLeads({ page_size: 100 }) : Promise.resolve(null),
        canAgent ? apiClient.getFollowUps({ page_size: 100 }) : Promise.resolve(null),
        canAgent ? apiClient.getDeals({ page_size: 100 }) : Promise.resolve(null),
        canAgent ? apiClient.getRentals() : Promise.resolve(null),
        apiClient.getSettings(),
        canAdmin ? apiClient.getUsers() : Promise.resolve(null),
        canAgent ? apiClient.getSiteVisits() : Promise.resolve(null),
        canAdmin ? apiClient.getAdvances() : Promise.resolve(null),
        canAdmin ? apiClient.getInvestments() : Promise.resolve(null),
        canAgent ? apiClient.getMatches() : Promise.resolve(null),
        apiClient.getRecentActivities(),
        canAdmin ? apiClient.getInvestors() : Promise.resolve(null),
        canAgent ? apiClient.getTenants() : Promise.resolve(null),
        canAdmin ? apiClient.getExpenses() : Promise.resolve(null),
        canAgent ? apiClient.getDocuments() : Promise.resolve(null),
      ]);
      const [
        propsRes,
        sellersRes,
        leadsRes,
        followUpsRes,
        dealsRes,
        rentalsRes,
        settingsRes,
        usersRes,
        visitsRes,
        advancesRes,
        investmentsRes,
        matchesRes,
        activitiesRes,
        investorsRes,
        tenantsRes,
        expensesRes,
        documentsRes,
      ] = results;

      const hasRealFailure = results.some((r) => {
        if (r.status !== 'rejected') return false;
        const reason: any = r.reason;
        if (reason?.status === 403) return false;
        return true;
      });
      if (hasRealFailure) {
        notify('Failed to load some CRM data from the server. Please refresh or check your connection.', 'error');
      }

      setDb((prev) => {
        const next = { ...prev };
        if (propsRes.status === 'fulfilled' && propsRes.value?.items) {
          const collectedImages: CRMDatabase['propertyImages'] = [];
          const collectedDocs: CRMDatabase['propertyDocuments'] = [];
          next.properties = propsRes.value.items.map((p: any) => {
            if (Array.isArray(p.images)) {
              for (const img of p.images) {
                collectedImages.push({
                  id: img.id,
                  propertyId: img.property_id || p.id,
                  url: img.url,
                  caption: img.caption || '',
                  isPrimary: Boolean(img.is_primary ?? img.isPrimary),
                  mediaType: img.media_type || img.mediaType || 'photo',
                  mimeType: img.mime_type || img.mimeType,
                  created_at: img.created_at || '',
                });
              }
            }
            if (Array.isArray(p.documents)) {
              for (const d of p.documents) {
                collectedDocs.push({
                  id: d.id,
                  entityType: d.entity_type || 'Property',
                  entityId: d.entity_id || p.id,
                  name: d.name,
                  displayName: d.display_name || d.displayName || d.name,
                  downloadUrl: d.download_url || d.downloadUrl || `/api/documents/${d.id}/download`,
                  docType: d.doc_type || d.docType || 'Other',
                  fileSize: formatFileSize(d.file_size ?? d.fileSize),
                  uploadedAt: d.uploaded_at || d.created_at || '',
                  notes: d.notes || '',
                });
              }
            }
            const areaVal = p.area_value !== undefined ? Number(p.area_value) : p.areaValue;
            const areaUnit = p.area_unit || p.areaUnit || 'Cents';
            const expectedNum = p.expected_price !== undefined ? Number(p.expected_price) : p.expectedPrice;
            const marketNum = p.market_price !== undefined && p.market_price !== null ? Number(p.market_price) : p.marketPrice;
            return {
              ...p,
              sellerId: p.seller_id || p.sellerId || '',
              assignedAgentId: p.assigned_agent_id || p.assignedAgentId || '',
              location: p.location || p.locality || p.panchayath || p.district || '',
              locality: p.locality || '',
              panchayath: p.panchayath || '',
              district: p.district || '',
              fullAddress: p.full_address || p.fullAddress || '',
              googleMapsUrl: p.google_maps_url || p.googleMapsUrl || '',
              areaValue: areaVal,
              areaUnit,
              areaDisplay: p.areaDisplay || (areaVal !== undefined ? `${areaVal} ${areaUnit}` : ''),
              expectedPrice: expectedNum,
              askingPrice: expectedNum ?? p.askingPrice,
              marketPrice: marketNum,
              roadConnectivity: p.road_connectivity ?? p.roadConnectivity ?? '',
              distanceToHighway: p.distance_to_highway ?? p.distanceToHighway ?? '',
              nearbyLandmarks: p.nearby_landmarks ?? p.nearbyLandmarks ?? '',
              waterAvailability: p.water_availability ?? p.waterAvailability ?? '',
              boundaryDetails: p.boundary_details ?? p.boundaryDetails ?? '',
              otherFeatures: p.other_features ?? p.otherFeatures ?? '',
              sellerRelationship: p.seller_relationship ?? p.sellerRelationship ?? 'Owner',
              runningCategory: p.running_category || p.runningCategory || 'Active Listing',
              isManaged: Boolean(p.is_managed ?? p.isManaged),
              internalNotes: p.internal_notes ?? p.internalNotes ?? '',
              nextFollowUpDate: p.next_follow_up_date || p.nextFollowUpDate,
              priceHistory: p.price_history || p.priceHistory || [],
              status: p.status || 'Available',
              listedDate: p.listed_date || p.listedDate || p.created_at,
              addedDate: p.added_date || p.addedDate || p.created_at,
              bedrooms: p.bedrooms,
              bathrooms: p.bathrooms,
            };
          });
          next.propertyImages = collectedImages;
          if (!(documentsRes.status === 'fulfilled' && Array.isArray(documentsRes.value))) {
            next.propertyDocuments = collectedDocs;
          }
        }
        if (documentsRes.status === 'fulfilled' && Array.isArray(documentsRes.value)) {
          next.propertyDocuments = documentsRes.value.map((d: any) => ({
            id: d.id,
            entityType: d.entity_type || 'Property',
            entityId: d.entity_id || '',
            name: d.name,
            displayName: d.display_name || d.displayName || d.name,
            downloadUrl: d.download_url || d.downloadUrl || `/api/documents/${d.id}/download`,
            docType: d.doc_type || d.docType || 'Other',
            fileSize: formatFileSize(d.file_size ?? d.fileSize),
            uploadedAt: d.uploaded_at || d.created_at || '',
            notes: d.notes || '',
          }));
        }
        if (sellersRes.status === 'fulfilled' && sellersRes.value?.items) {
          next.sellers = sellersRes.value.items.map((s: any) => ({
            ...s,
            address: s.address || '',
            assignedAgentId: s.assigned_agent_id || s.assignedAgentId || '',
            relationshipWithProperty: s.relationship_with_property || s.relationshipWithProperty || 'Owner',
            lastContactAt: s.last_contacted_date || s.lastContactAt || s.created_at,
          }));
        }
        if (leadsRes.status === 'fulfilled' && leadsRes.value?.items) {
          next.leads = leadsRes.value.items.map((l: any) => ({
            ...l,
            assignedAgentId: l.assigned_agent_id || l.assignedAgentId || '',
            leadSource: l.lead_source || l.leadSource || 'Website',
            preferredLocation: l.preferred_location ?? l.preferredLocation ?? '',
            requirementDescription: l.requirement_description ?? l.requirementDescription ?? '',
            propertyType: l.property_type || l.propertyType || 'Any',
            propertyCategory: l.property_category || l.propertyCategory || 'Any',
            minBudget: l.min_budget !== undefined ? Number(l.min_budget) : (l.minBudget || 0),
            maxBudget: l.max_budget !== undefined ? Number(l.max_budget) : (l.maxBudget || 0),
            nextFollowUpDate: l.next_follow_up_date || l.nextFollowUpDate || '',
            lastContactedDate: l.last_contacted_date || l.lastContactedDate,
            lastContactMethod: l.last_contact_method || l.lastContactMethod,
            lastConversationNotes: l.last_conversation_notes || l.lastConversationNotes,
            notes: l.notes ?? '',
          }));
        }
        if (followUpsRes.status === 'fulfilled' && followUpsRes.value?.items) {
          next.followUps = followUpsRes.value.items.map((f: any) => ({
            ...f,
            assignedAgentId: f.assigned_agent_id || f.assignedAgentId || '',
            relatedType: f.related_type || f.relatedType || 'Lead',
            relatedId: f.related_id || f.relatedId || '',
            propertyId: f.property_id || f.propertyId,
            activityType: f.activity_type || f.activityType || 'Call',
            completedAt: f.completed_at || f.completedAt,
          }));
        }
        if (dealsRes.status === 'fulfilled' && dealsRes.value?.items) {
          next.deals = dealsRes.value.items.map((d: any) => {
            const agreed = d.agreed_price !== undefined ? Number(d.agreed_price) : (d.final_price !== undefined ? Number(d.final_price) : (d.agreedPrice || 0));
            return {
              ...d,
              propertyId: d.property_id || d.propertyId || '',
              leadId: d.lead_id || d.leadId || '',
              sellerId: d.seller_id || d.sellerId || '',
              assignedAgentId: d.assigned_agent_id || d.assignedAgentId || '',
              dealType: d.deal_type || d.dealType || 'Sale',
              agreedPrice: agreed,
              finalPrice: agreed,
              commissionRate: d.commission_rate !== undefined ? Number(d.commission_rate) : (d.commissionRate || 0),
              commissionAmount: d.commission_amount !== undefined ? Number(d.commission_amount) : (d.commissionAmount || 0),
              dealDate: d.deal_date || d.dealDate || '',
              closingDate: d.closing_date || d.closingDate,
            };
          });
        }
        if (rentalsRes.status === 'fulfilled' && Array.isArray(rentalsRes.value)) {
          next.rentalBookings = rentalsRes.value.map((r: any) => ({
            ...r,
            propertyId: r.property_id || r.propertyId || '',
            tenantId: r.tenant_id || r.tenantId,
            rentalType: r.rental_type || r.rentalType || 'Long-Term',
            rateAmount: r.rate_amount !== undefined ? Number(r.rate_amount) : r.rateAmount,
            bookingDate: r.booking_date || r.bookingDate,
            checkIn: r.check_in || r.checkIn,
            checkOut: r.check_out || r.checkOut,
            contractRef: r.contract_ref || r.contractRef || '',
            incomeReceived: r.income_received !== undefined ? Number(r.income_received) : r.incomeReceived,
            maintenanceNotes: r.maintenance_notes || r.maintenanceNotes || '',
          }));
        }
        if (visitsRes.status === 'fulfilled' && Array.isArray(visitsRes.value)) {
          next.siteVisits = visitsRes.value.map((v: any) => ({
            ...v,
            propertyId: v.property_id || v.propertyId || '',
            leadId: v.lead_id || v.leadId || '',
            agentId: v.agent_id || v.agentId || '',
            scheduledDate: v.scheduled_date || v.scheduledDate || '',
            scheduledTime: v.scheduled_time || v.scheduledTime || '',
            meetingLocation: v.meeting_location || v.meetingLocation || '',
            visitOutcome: v.visit_outcome || v.visitOutcome,
          }));
        }
        if (advancesRes.status === 'fulfilled' && Array.isArray(advancesRes.value)) {
          next.sellerAdvances = advancesRes.value.map((a: any) => ({
            ...a,
            sellerId: a.seller_id || a.sellerId || '',
            propertyId: a.property_id || a.propertyId || '',
            amount: a.amount !== undefined ? Number(a.amount) : 0,
            collectionDate: a.collection_date || a.collectionDate || '',
            paymentMethod: a.payment_method || a.paymentMethod || 'UPI',
            transactionReference: a.transaction_reference || a.transactionReference || '',
            refundAmount: a.refund_amount !== undefined && a.refund_amount !== null ? Number(a.refund_amount) : undefined,
            refundDate: a.refund_date || a.refundDate,
            adjustedDealId: a.adjusted_deal_id || a.adjustedDealId,
            recordedBy: a.recorded_by || a.recordedBy || '',
          }));
        }
        if (investmentsRes.status === 'fulfilled' && Array.isArray(investmentsRes.value)) {
          next.investments = investmentsRes.value.map((inv: any) => ({
            ...inv,
            propertyId: inv.property_id || inv.propertyId || '',
            investorId: inv.investor_id || inv.investorId || '',
            investmentAmount: inv.investment_amount !== undefined ? Number(inv.investment_amount) : 0,
            additionalExpenses: inv.additional_expenses !== undefined ? Number(inv.additional_expenses) : 0,
            expectedReturn: inv.expected_return !== undefined ? Number(inv.expected_return) : 0,
            actualReturn: inv.actual_return !== undefined ? Number(inv.actual_return) : 0,
            investmentDate: inv.investment_date || inv.investmentDate || '',
            durationMonths: inv.duration_months !== undefined ? Number(inv.duration_months) : 12,
          }));
        }
        if (matchesRes.status === 'fulfilled' && Array.isArray(matchesRes.value)) {
          next.propertyMatches = matchesRes.value.map((m: any) => ({
            ...m,
            leadId: m.lead_id || m.leadId || '',
            propertyId: m.property_id || m.propertyId || '',
            matchScore: m.match_score !== undefined ? Number(m.match_score) : (m.matchScore || 50),
            matchReasons: Array.isArray(m.match_reasons)
              ? m.match_reasons
              : typeof m.match_reasons === 'string'
              ? (() => {
                  try {
                    return JSON.parse(m.match_reasons);
                  } catch {
                    return [];
                  }
                })()
              : [],
            buyerInterest: m.buyer_interest || m.buyerInterest || 'Pending',
            siteVisitScheduled: Boolean(m.site_visit_scheduled ?? m.siteVisitScheduled),
            isShared: Boolean(m.is_shared ?? m.isShared),
          }));
        }
        if (activitiesRes.status === 'fulfilled' && Array.isArray(activitiesRes.value)) {
          next.activityLogs = activitiesRes.value.map((a: any) => ({
            ...a,
            entityType: a.entity_type || a.entityType || '',
            entityId: a.entity_id || a.entityId || '',
            actorId: a.actor_id || a.actorId || '',
            timestamp: a.created_at || a.timestamp || '',
          }));
        }
        if (investorsRes.status === 'fulfilled' && Array.isArray(investorsRes.value)) {
          next.investors = investorsRes.value.map((inv: any) => ({
            ...inv,
            email: inv.email || '',
            notes: inv.notes || '',
          }));
        }
        if (tenantsRes.status === 'fulfilled' && Array.isArray(tenantsRes.value)) {
          next.tenants = tenantsRes.value.map((t: any) => ({
            ...t,
            email: t.email || '',
            idProof: t.id_proof || t.idProof || '',
            notes: t.notes || '',
          }));
        }
        if (expensesRes.status === 'fulfilled' && Array.isArray(expensesRes.value)) {
          next.expenses = expensesRes.value.map((ex: any) => ({
            ...ex,
            entityType: ex.entity_type || ex.entityType || 'Rental',
            entityId: ex.entity_id || ex.entityId || '',
            amount: ex.amount !== undefined ? Number(ex.amount) : 0,
            description: ex.description || '',
          }));
        }
        if (settingsRes.status === 'fulfilled' && settingsRes.value) {
          next.settings = {
            ...next.settings,
            ...settingsRes.value,
            followUpDefaults: {
              ...next.settings.followUpDefaults,
              ...(settingsRes.value.followUpDefaults || {}),
            },
          };
        }
        if (usersRes.status === 'fulfilled' && Array.isArray(usersRes.value)) {
          next.users = usersRes.value.map((u: any) => ({
            ...u,
            avatarUrl: u.avatar_url || u.avatarUrl || '',
            role: u.role || 'Agent',
            active: u.active !== undefined ? u.active : true,
          }));
        }
        return next;
      });
    } catch (e) {
      notify('Failed to load some CRM data from the server. Please refresh or check your connection.', 'error');
    }
  }, [authUser?.role, notify]);

  const login = useCallback(
    async (username: string, password: string) => {
      const res = await apiClient.login(username, password);
      setAuthUser(res.user);
      setIsAuthenticated(true);
      notify(`Welcome back, ${res.user.name}!`, 'success');
      refreshDb(res.user.role);
      navigate({ page: 'dashboard' }, { showLoader: true });
    },
    [navigate, notify, refreshDb]
  );

  const logout = useCallback(() => {
    apiClient.logout();
    setIsAuthenticated(false);
    setAuthUser(null);
    notify('You have been signed out.', 'info');
    navigate({ page: 'login' });
  }, [navigate, notify]);

  const withLoader = useCallback(
    async <T,>(fn: () => Promise<T> | T, delayMs = 340): Promise<T> => {
      setIsLoading(true);
      try {
        const result = await fn();
        await new Promise((res) => window.setTimeout(res, delayMs));
        return result;
      } finally {
        setIsLoading(false);
      }
    },
    []
  );

  const updateDb = useCallback(
    (updater: (prev: CRMDatabase) => CRMDatabase, toastMsg?: string): boolean => {
      try {
        setDb((prev) => updater(prev));
        if (toastMsg) notify(toastMsg, 'success');
        return true;
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Operation failed.';
        notify(msg, 'error');
        return false;
      }
    },
    [notify]
  );

  const resetDemo = useCallback(() => {
    setIsLoading(true);
    window.setTimeout(() => {
      const fresh = crmService.resetToDemo();
      setDb(fresh);
      setIsLoading(false);
      notify('Sample agency records restored.', 'info');
    }, 500);
  }, [notify]);

  // Current user is either the authenticated user from backend or fallback to db user
  const currentUser: User = useMemo(() => {
    if (authUser) {
      return authUser;
    }
    return (
      db.users.find((u) => u.id === db.settings.currentUserId) ||
      db.users[0]
    );
  }, [authUser, db.users, db.settings.currentUserId]);

  const currentUserId = currentUser?.id;
  const isAdmin = currentUser?.role === 'Admin';
  const isTelecaller = currentUser?.role === 'Telecaller';

  // Access control scoping: Admins and Telecallers see all properties & sellers
  const visibleProperties = useMemo(
    () =>
      !currentUserId
        ? []
        : isAdmin || isTelecaller
        ? db.properties
        : db.properties.filter((p) => p.assignedAgentId === currentUserId),
    [db.properties, isAdmin, isTelecaller, currentUserId]
  );

  const visibleSellers = useMemo(
    () =>
      !currentUserId
        ? []
        : isAdmin || isTelecaller
        ? db.sellers
        : db.sellers.filter((s) => s.assignedAgentId === currentUserId),
    [db.sellers, isAdmin, isTelecaller, currentUserId]
  );

  const visibleLeads = useMemo(
    () =>
      !currentUserId
        ? []
        : isAdmin
        ? db.leads
        : db.leads.filter((l) => l.assignedAgentId === currentUserId),
    [db.leads, isAdmin, currentUserId]
  );

  const visibleFollowUps = useMemo(
    () =>
      !currentUserId
        ? []
        : isAdmin
        ? db.followUps
        : db.followUps.filter((f) => f.assignedAgentId === currentUserId),
    [db.followUps, isAdmin, currentUserId]
  );

  const visibleDeals = useMemo(
    () =>
      !currentUserId
        ? []
        : isAdmin
        ? db.deals
        : db.deals.filter((d) => d.assignedAgentId === currentUserId),
    [db.deals, isAdmin, currentUserId]
  );

  const value: CRMContextValue = {
    db,
    currentUser,
    isAuthenticated,
    isAdmin,
    route,
    navigate,
    login,
    logout,
    isLoading,
    setIsLoading,
    withLoader,
    toasts,
    notify,
    dismissToast,
    updateDb,
    resetDemo,
    refreshDb,
    visibleProperties,
    visibleSellers,
    visibleLeads,
    visibleFollowUps,
    visibleDeals,
  };

  return <CRMContext.Provider value={value}>{children}</CRMContext.Provider>;
};

export function useCRM(): CRMContextValue {
  const ctx = useContext(CRMContext);
  if (!ctx) throw new Error('useCRM must be used within CRMProvider');
  return ctx;
}
