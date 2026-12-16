import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getMe, googleSignIn, login, logout, register } from '../api/auth'

export const ME_KEY = ['auth', 'me'] as const

export function useMe() {
  return useQuery({ queryKey: ME_KEY, queryFn: getMe, retry: false, staleTime: 60_000 })
}

export function useLogin() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: login,
    onSuccess: (user) => queryClient.setQueryData(ME_KEY, user),
  })
}

export function useRegister() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: register,
    onSuccess: (user) => queryClient.setQueryData(ME_KEY, user),
  })
}

export function useGoogleSignIn() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: googleSignIn,
    onSuccess: (user) => queryClient.setQueryData(ME_KEY, user),
  })
}

export function useLogout() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: logout,
    // Drop every cached query so nothing from this session leaks into the next one.
    onSettled: () => queryClient.clear(),
  })
}
